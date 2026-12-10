"""Export: a workspace as one zip, to keep, replay or load elsewhere.

    journal.jsonl   every move, in order, with what chose it, why, and on what evidence
    <name>.rl       the Relate store itself, one file (`relate clone` of the workspace's store)
    graph.cypher    the graph as Cypher statements, for Neo4j or Aura: the nodes the hosted copy to Aura
                    chooses (hosted/aura-scope.cypher: every node but packages, and a file only when it
                    reaches a service or another repository), with their relationships
    README.txt      what each file is, and how to load it

graph.cypher loads into an empty database: `cypher-shell -f graph.cypher`, or paste it into Neo4j Browser.
Nodes are made in batches under a temporary label, so the relationships can find them; the label, its
property and its index are taken away at the end.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

import relate

from memory import CONSTRAINTS as MEMORY_KEYS
from scan.load import CONSTRAINTS as SCAN_KEYS

ROOT = Path(__file__).resolve().parent
SCOPE = ROOT / "hosted" / "aura-scope.cypher"
KEYS = {**SCAN_KEYS, **MEMORY_KEYS, "Move": "id"}  # each kept unique in the store, and so in Neo4j
TEMP, MARK, INDEX = "Exported", "_export", "exported_node"  # how the relationships find their nodes while loading
BATCH = 200
NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class Failed(Exception):
    """The store could not be copied or read."""


def name(word: str) -> str:
    """A label, type or key as Cypher writes it: bare when it can be, else in backticks."""
    return word if NAME.match(word) else "`" + word.replace("`", "``") + "`"


def literal(value) -> str:
    """A Cypher literal for a property value: text, a number, true or false, or a list of them."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value) if value == value and value not in (float("inf"), float("-inf")) else "null"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(literal(v) for v in value) + "]"
    text = str(value).replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    return "'" + text + "'"


def props(values: dict) -> str:
    return "{" + ", ".join(f"{name(k)}: {literal(v)}" for k, v in sorted(values.items()) if v is not None) + "}"


def chunks(items: list, size: int = BATCH):
    for i in range(0, len(items), size):
        yield items[i:i + size]


EVERYTHING = "MATCH (n) OPTIONAL MATCH (n)-[r]->(m) RETURN n, r, m"


def scoped(store: Path, whole: bool = False) -> tuple[dict, dict, int]:
    """The nodes and relationships of `store` the copy to Aura chooses (or all of them, `whole`), each by its element
    id, and how many nodes the store holds."""
    conn = relate.connect(str(store), read_only=True)
    try:
        rows = conn.execute(EVERYTHING if whole else SCOPE.read_text(encoding="utf-8")).fetchall()
        total = conn.execute("MATCH (n) RETURN count(n) AS n").fetchall()[0]["n"]
    finally:
        conn.close()
    nodes, rels = {}, {}
    for row in rows:
        for key in ("n", "m"):
            if row[key] is not None:
                nodes.setdefault(row[key].element_id, row[key])
        if row["r"] is not None:
            rels.setdefault(row["r"].element_id, row["r"])
    return nodes, rels, total


# The label a node is drawn and keyed by, when it has several: the first of these it has.
FIRST = ("Repo", "File", "Service", "Org", "Feature", "Asset", "Place", "Region", "Question", "Fact", "Look", "Move",
         "Account", "Zone", "Host", "Deployment", "CalledApp", "Resolution", "Connector", "Workspace")


def plain(value):
    """A property value as JSON holds it: a date or a time as its text."""
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    return str(value)


def graph(store: Path) -> dict:
    """The Graph view's data: the nodes and relationships graph.cypher holds, each node with an id that stays the same
    when the store is rebuilt (its label and its unique key, or its name, or its properties), so a view can keep
    where it drew a node while a workspace grows."""
    nodes, rels, total = scoped(store)
    ids, out = {}, []
    for eid, n in nodes.items():
        label = next((x for x in FIRST if x in n.labels), sorted(n.labels)[0] if n.labels else "Node")
        props = {k: plain(v) for k, v in n.properties.items() if v is not None}
        key = KEYS.get(label)
        if key and props.get(key) is not None:
            ident = f"{label}:{props[key]}"
        elif props.get("id") is not None or props.get("key") is not None or props.get("name") is not None:
            ident = f"{label}:{props.get('id') or props.get('key') or props.get('name')}"
        else:
            ident = f"{label}:" + hashlib.sha1(json.dumps(props, sort_keys=True).encode("utf-8")).hexdigest()[:12]
        while ident in ids.values():  # two nodes alike: the second keeps its own place all the same
            ident += "'"
        ids[eid] = ident
        name = next((str(props[k]) for k in ("name", "title", "path", "target", "key", "id") if props.get(k) not in (None, "")), label)
        out.append({"id": ident, "label": label, "labels": sorted(n.labels), "name": name, "props": props})
    at = {eid: i for i, eid in enumerate(ids)}  # an edge names its ends by their place in `nodes`: half the size
    edges = [{"s": at[r.start_node_element_id], "t": at[r.end_node_element_id], "type": r.type,
              "props": {k: plain(v) for k, v in r.properties.items() if v is not None}}
             for r in rels.values() if r.start_node_element_id in at and r.end_node_element_id in at]
    return {"repos": sorted(n["name"] for n in out if n["label"] == "Repo"), "nodes": out, "edges": edges, "total": total}


def cypher(store: Path, title: str = "", whole: bool = False) -> str:
    """The graph in `store`, scoped as the copy to Aura is (or `whole`), as Cypher statements that load into an
    empty database."""
    nodes, rels, total = scoped(store, whole)
    number = {eid: i for i, eid in enumerate(nodes)}
    out = [f"// {title or store.name}: {len(nodes)} nodes and {len(rels)} relationships, exported from Sovereign Stack.",
           "// The whole store." if whole else
           f"// The store holds {total} nodes: packages, and files that reach nothing outside their repository, are left out.",
           "// Loads into an empty database: cypher-shell -f graph.cypher, or paste it into Neo4j Browser.", ""]
    labels = sorted({label for n in nodes.values() for label in n.labels})
    for label in labels:
        if label in KEYS:
            out.append(f"CREATE CONSTRAINT {label.lower()}_{KEYS[label]} IF NOT EXISTS FOR (n:{name(label)}) REQUIRE n.{name(KEYS[label])} IS UNIQUE;")
    out.append(f"CREATE INDEX {INDEX} IF NOT EXISTS FOR (n:{TEMP}) ON (n.{MARK});")
    groups: dict[tuple, list] = {}
    for eid, n in nodes.items():
        groups.setdefault(tuple(sorted(n.labels)), []).append((number[eid], n))
    for group, members in sorted(groups.items()):
        tags = "".join(":" + name(label) for label in group)
        for part in chunks(members):
            rows_text = ",\n  ".join(f"{{i: {i}, p: {props(dict(n.properties))}}}" for i, n in part)
            out.append(f"UNWIND [\n  {rows_text}\n] AS row\nCREATE (n{tags}:{TEMP}) SET n = row.p, n.{MARK} = row.i;")
    by_type: dict[str, list] = {}
    for r in rels.values():
        by_type.setdefault(r.type, []).append(r)
    for kind, members in sorted(by_type.items()):
        for part in chunks(members):
            rows_text = ",\n  ".join(f"{{a: {number[r.start_node_element_id]}, b: {number[r.end_node_element_id]}, p: {props(dict(r.properties))}}}"
                                     for r in part)
            out.append(f"UNWIND [\n  {rows_text}\n] AS row\nMATCH (a:{TEMP} {{{MARK}: row.a}}), (b:{TEMP} {{{MARK}: row.b}})\n"
                       f"CREATE (a)-[r:{name(kind)}]->(b) SET r = row.p;")
    out.append(f"MATCH (n:{TEMP}) REMOVE n:{TEMP}, n.{MARK};")
    out.append(f"DROP INDEX {INDEX} IF EXISTS;")
    return "\n".join(out) + "\n"


def readme(title: str, store_name: str, stats: str, journal: bool = True) -> str:
    moves = """journal.jsonl
  Every move made in this workspace, in order: what chose it (you, or the agent and its reason), what
  it read, and what it found. One JSON object a line.

""" if journal else ""
    made_up = ("Simulated workspaces read constructed accounts and repositories. No such company exists." if journal else
               "A workspace marked as a constructed example reads made-up accounts and repositories: no such company exists.")
    return f"""{title}, exported from Sovereign Stack.

{stats}

{moves}{store_name}
  The Relate store itself, in one file. Open it with Relate: relate -d {store_name}
  Or serve it to the pages: uv run python serve.py --store {store_name}

graph.cypher
  The graph as Cypher statements, for Neo4j or Aura: every node but packages, and a file only when it
  reaches a service or another repository (the same choice as the hosted copy to Aura).
  It loads into an empty database: cypher-shell -f graph.cypher, or paste it into Neo4j Browser.

{made_up}
"""


def relate_command() -> str | None:
    """The relate command, where the Relate installer puts it, or None: a clone of this repository has the Python
    package only."""
    found = shutil.which("relate") or str(Path.home() / ".local" / "bin" / "relate")
    return found if Path(found).exists() else None


def statements(text: str) -> list[str]:
    """The statements of a Cypher script as cypher() writes it: comments dropped, one statement ending each ';'
    line. No literal holds a line break (literal() escapes it), so a statement's end is a ';' at a line's end."""
    body = "\n".join(line for line in text.splitlines() if not line.startswith("//"))
    return [x.strip() for x in body.split(";\n") if x.strip().rstrip(";").strip()]


def rebuild(store: Path, into: Path) -> None:
    """Copy a store without the relate command: its whole graph, written into a new .rl by the Python package.
    Labels, properties and relationships are the same; the internal ids are new."""
    conn = relate.connect(str(into))
    try:
        for statement in statements(cypher(store, whole=True)):
            conn.execute(statement.rstrip(";"))
            conn.commit()
    finally:
        conn.close()


def bundle(folder: Path | None, meta: dict, store: Path) -> tuple[str, bytes]:
    """The zip for a workspace: (its file name, its bytes). The store is cloned first, so what is read is one
    moment of it, and nothing in the workspace is written. With no `folder` (the store the main page reads, which
    has no journal of moves) the zip holds the store and graph.cypher only, and is named after the title."""
    relate_bin = relate_command()
    slug = re.sub(r"[^a-z0-9]+", "-", (meta.get("title") or meta.get("id") or "").lower()).strip("-") or "workspace"
    base = f"{slug}-{meta['id']}" if meta.get("id") else slug
    store_name = f"{slug}.rl"
    with tempfile.TemporaryDirectory(prefix="export-") as tmp:
        copy = Path(tmp) / store_name
        if store.exists():
            if relate_bin:  # the store itself, as Relate copies it
                done = subprocess.run([relate_bin, "clone", str(store), str(copy)], capture_output=True, text=True, timeout=120)
                if done.returncode != 0 or not copy.exists():
                    raise Failed("the store could not be copied: " + (done.stderr.strip().splitlines() or ["relate clone failed"])[-1])
            else:  # no relate command: the same graph, written into a new store by the Python package
                try:
                    rebuild(store, copy)
                except relate.Error as why:
                    raise Failed(f"the store could not be copied: {why}") from why
            graph = cypher(copy, meta.get("title", ""))
        else:
            graph = "// Nothing has been read in this workspace yet: no move has been made.\n"
        counts = re.search(r": (\d+) nodes and (\d+) relationships.*\n// The store holds (\d+) nodes", graph)
        first = (f"The store holds {counts[3]} nodes. graph.cypher holds {counts[1]} of them, with {counts[2]} relationships."
                 if counts else "Nothing has been read in this workspace yet.")
        journal = folder / "journal.jsonl" if folder is not None else None
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(f"{base}/README.txt", readme(meta.get("title") or meta.get("id") or slug, store_name, first, journal is not None))
            if journal is not None:
                z.writestr(f"{base}/journal.jsonl", journal.read_bytes() if journal.exists() else b"")
            if copy.exists():
                z.write(copy, f"{base}/{store_name}")
            z.writestr(f"{base}/graph.cypher", graph)
    return base + ".zip", buffer.getvalue()


if __name__ == "__main__":  # print the Cypher for a store: uv run python export.py <store>
    import sys
    print(cypher(Path(sys.argv[1])), end="")
