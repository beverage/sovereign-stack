"""Workspaces: which repositories, accounts and DNS zones are read together.

One store holds everything that was scanned and read. A workspace is a named part of it: the
repositories of one product, and the accounts and zones connected for it. What is known about
providers (services, organisations, ownership) is not split: every workspace reads the same facts.

The mapping is workspaces.toml, a file in git. `sync` folds it into the store, and every scan calls
it after the account sync, so a store rebuilt from a clone has the same workspaces:

    (:Workspace {key, name, constructed})-[:INCLUDES {evidence, basis, source}]->(:Repo | :Account | :Zone)

An assignment that rests on what somebody said, and on nothing that was read, is written in the file as
a statement and stays one in the graph: its INCLUDES carries stated_text, stated_by and stated_on, as
account/stated.json does for a deployment, and it is printed as a statement wherever it is listed.

A thing belongs to at most one workspace. What no workspace claims stays in the store and is reported
as unassigned; a name in the file that matches nothing in the store is reported too. Workspaces are
not closed: a file in one can call an app that a repository in another deploys. `overview` lists those
calls, so that a chain is shown crossing into the other workspace by name, never merged into it.

    uv run python -m workspaces --store <store>     # fold workspaces.toml into a store again
"""
from __future__ import annotations

import argparse
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MAPPING = ROOT / "workspaces.toml"
KINDS = {"Repo": "name", "Account": "key", "Zone": "name"}  # label -> the property a claim is matched on
WORDS = {"Repo": "repository", "Account": "account", "Zone": "zone"}


def label(workspace: dict) -> str:
    """A workspace's name as it is shown. A constructed example says so wherever it is named."""
    return f"{workspace['name']} (constructed example)" if workspace.get("constructed") else workspace["name"]


def _line(text: str, table: str, field: str, needle: str) -> int | None:
    """The line of workspaces.toml, inside one field of one workspace's table, that carries a quoted name."""
    inside, current = False, None
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith("["):
            inside, current = line.strip() == f"[{table}]", None
            continue
        if assigned := re.match(r"\s*([A-Za-z_]+)\s*=", line):
            current = assigned.group(1)
        if inside and current == field and f'"{needle}"' in line:
            return number
    return None


def _claims(text: str, root: Path) -> tuple[list[dict], list[dict], list[str]]:
    """Read the mapping: the workspaces in file order, what each claims, and anything in the file that cannot be used."""
    workspaces, claims, problems = [], [], []
    for position, (key, table) in enumerate(tomllib.loads(text).items()):
        if not isinstance(table, dict):
            problems.append(f"{key}: not a workspace table")
            continue
        workspaces.append({"key": key, "name": table.get("name") or key, "constructed": bool(table.get("constructed")),
                           "position": position, "patterns": list(table.get("repos_under", []))})

        def claim(kind: str, ident: str, field: str, shown: str, needle: str, basis: str, folder: str | None = None,
                  entry: dict | None = None) -> None:
            said = {"stated_text": (entry or {}).get("stated"), "stated_by": (entry or {}).get("by"), "stated_on": (entry or {}).get("on")}
            if said["stated_text"] and not (said["stated_by"] and said["stated_on"]):
                problems.append(f"{key}: the statement about {shown} needs who said it (by) and when (on)")
                return
            if said["stated_text"]:
                basis += f", on a statement, not a read: {said['stated_by']} said on {said['stated_on']}: \"{said['stated_text']}\""
            number = _line(text, key, field, needle)
            claims.append({"workspace": key, "kind": kind, "id": ident, "shown": shown, "folder": folder, **said,
                           "evidence": f"{MAPPING.name}:{number}" if number else MAPPING.name, "basis": f"[{key}] {field} {basis}"})

        def named(entry) -> tuple[str, dict | None]:
            """An entry is a name, or a table with a name and a statement behind it."""
            return (entry.get("name"), entry) if isinstance(entry, dict) else (entry, None)

        for name, entry in map(named, table.get("repos", [])):
            claim("Repo", name, "repos", name, name, "names it", entry=entry)
        for pattern in table.get("repos_under", []):
            if Path(pattern).is_absolute() or ".." in Path(pattern).parts:
                problems.append(f"{key}: repos_under \"{pattern}\" must stay inside this folder")
                continue
            for folder in sorted(p for p in root.glob(pattern) if p.is_dir() and not p.name.startswith(".")):
                # the scan names a repository after its directory (scan_repo: root.resolve().name) and keeps no path
                claim("Repo", folder.resolve().name, "repos_under", folder.resolve().name, pattern,
                      f"\"{pattern}\" matches the directory {folder.relative_to(root).as_posix()}", folder.relative_to(root).as_posix())
        for account in table.get("accounts", []):
            service, org = account.get("service"), account.get("org")
            claim("Account", f"{service}\x00{org}", "accounts", f"{service} {org}", org, f"names {service} {org}", entry=account)
        for zone, entry in map(named, table.get("zones", [])):
            claim("Zone", zone, "zones", zone, zone, "names it", entry=entry)
    return workspaces, claims, problems


def sync(conn, mapping: Path = MAPPING, root: Path = ROOT) -> dict:
    """Fold workspaces.toml into the store. Safe to run again: it clears what it wrote and writes it anew."""
    conn.execute("CREATE CONSTRAINT workspace_key IF NOT EXISTS FOR (n:Workspace) REQUIRE n.key IS UNIQUE")
    conn.execute("MATCH (w:Workspace) DETACH DELETE w")
    text = mapping.read_text(encoding="utf-8") if mapping.is_file() else ""
    workspaces, claims, problems = _claims(text, root)
    # what the store holds; an account is named in the file by service and organisation, and matched to its key
    store = {"Repo": {r["name"]: r["name"] for r in conn.execute("MATCH (r:Repo) RETURN r.name AS name")},
             "Account": {f"{r['service']}\x00{r['org']}": r["key"] for r in conn.execute("MATCH (c:Account) RETURN c.key AS key, c.service AS service, c.org AS org")},
             "Zone": {r["name"]: r["name"] for r in conn.execute("MATCH (z:Zone) RETURN z.name AS name")}}
    wanted: dict[tuple[str, str], set[str]] = {}
    for c in claims:
        wanted.setdefault((c["kind"], c["id"]), set()).add(c["workspace"])
    notes = {w["key"]: {"missing": [], "not_scanned": [], "conflicts": []} for w in workspaces}
    edges, taken = [], set()
    for c in claims:
        what, others = f"{WORDS[c['kind']]} {c['shown']}", sorted(wanted[(c["kind"], c["id"])] - {c["workspace"]})
        if c["id"] not in store[c["kind"]]:
            # a directory a pattern matched that no scan read is not a mistake in the file: it has not been scanned into this store
            notes[c["workspace"]]["not_scanned" if c["folder"] else "missing"].append(c["folder"] or what)
        elif others:
            notes[c["workspace"]]["conflicts"].append(f"{what} (also claimed by {', '.join(others)}; left in neither)")
        elif (c["kind"], c["id"]) not in taken:  # named twice by the same workspace: the first mention is the evidence
            taken.add((c["kind"], c["id"]))
            edges.append({"workspace": c["workspace"], "kind": c["kind"], "id": store[c["kind"]][c["id"]], "evidence": c["evidence"],
                          "basis": c["basis"], "stated_text": c["stated_text"], "stated_by": c["stated_by"], "stated_on": c["stated_on"]})
    conn.execute("UNWIND $rows AS r MERGE (w:Workspace {key: r.key}) SET w += r, w.source = $source",
                 {"rows": [{**w, **notes[w["key"]]} for w in workspaces], "source": MAPPING.name})
    for kind, prop in KINDS.items():  # labels cannot be parameters; KINDS is a fixed table
        rows = [e for e in edges if e["kind"] == kind]
        if rows:
            conn.execute(f"UNWIND $rows AS r MATCH (w:Workspace {{key: r.workspace}}), (n:{kind} {{{prop}: r.id}}) "
                         "MERGE (w)-[i:INCLUDES]->(n) SET i.evidence = r.evidence, i.basis = r.basis, i.source = $source, "
                         "i.stated_text = r.stated_text, i.stated_by = r.stated_by, i.stated_on = r.stated_on",
                         {"rows": rows, "source": MAPPING.name})
    return {**overview(conn), "problems": problems}


def overview(store) -> dict:
    """Everything a page or a query needs to split a store by workspace, read from the store alone.

    `store` is an open connection or the path of a store (opened read-only and closed again). Returns:

      workspaces  in file order: key, name, label (the name, marked when constructed), constructed, repos,
                  accounts ({key, service, org}), zones, held (each thing with the evidence that it is held, and
                  stated_text, stated_by, stated_on when it is held on somebody's statement and not on a read),
                  patterns, and what the file names that the store lacks (missing, not_scanned, conflicts)
      of          which workspace holds what: {"Repo": {name: key}, "Account": {key: key}, "Zone": {name: key}}
      unassigned  repos, accounts and zones in the store that no workspace claims. An account whose zones are
                  claimed one by one is not listed here but under `split`.
      split       accounts held zone by zone: {key, service, org, zones: [{name, workspace}]}
      crossings   calls from a file in one workspace to an app a repository in another deploys, with evidence;
                  `probe` and `test` mark files the what-if counts set aside. `from` or `to` is None for a
                  repository no workspace holds.
    """
    if isinstance(store, (str, Path)):
        import relate
        conn = relate.connect(str(store), read_only=True)
        try:
            return overview(conn)
        finally:
            conn.close()
    conn = store
    rows = lambda cypher: [dict(r) for r in conn.execute(cypher)]
    workspaces = [{**w, "constructed": bool(w["constructed"]), "label": label(w), "repos": [], "accounts": [], "zones": [], "held": [],
                   **{k: list(w[k] or []) for k in ("patterns", "missing", "not_scanned", "conflicts")}}
                  for w in rows("MATCH (w:Workspace) RETURN w.key AS key, w.name AS name, w.constructed AS constructed, w.patterns AS patterns, "
                                "w.missing AS missing, w.not_scanned AS not_scanned, w.conflicts AS conflicts ORDER BY w.position")]
    by_key = {w["key"]: w for w in workspaces}
    of: dict[str, dict[str, str]] = {kind: {} for kind in KINDS}
    for kind, prop in KINDS.items():
        for r in rows(f"MATCH (w:Workspace)-[i:INCLUDES]->(n:{kind}) RETURN w.key AS workspace, n.{prop} AS id, "
                      f"i.evidence AS evidence, i.basis AS basis, i.stated_text AS stated_text, i.stated_by AS stated_by, "
                      f"i.stated_on AS stated_on ORDER BY id"):
            of[kind][r["id"]] = r["workspace"]
            by_key[r["workspace"]]["held"].append({"kind": kind, **{k: v for k, v in r.items() if k != "workspace"}})
    accounts = {r["key"]: r for r in rows("MATCH (c:Account) RETURN c.key AS key, c.service AS service, c.org AS org ORDER BY service, org")}
    zones = rows("MATCH (z:Zone) OPTIONAL MATCH (c:Account)-[:HOLDS]->(z) RETURN z.name AS name, c.key AS account ORDER BY name")
    for name, key in of["Repo"].items():
        by_key[key]["repos"].append(name)
    for account, key in of["Account"].items():
        by_key[key]["accounts"].append(accounts[account])
    for name, key in of["Zone"].items():
        by_key[key]["zones"].append(name)
    # a DNS account nobody claims whole is assigned zone by zone, which is not the same as unassigned
    split = [{**a, "zones": [{"name": z["name"], "workspace": of["Zone"].get(z["name"])} for z in zones if z["account"] == a["key"]]}
             for a in accounts.values() if a["key"] not in of["Account"] and any(z["account"] == a["key"] for z in zones)]
    unassigned = {
        "repos": [r["name"] for r in rows("MATCH (r:Repo) RETURN r.name AS name ORDER BY name") if r["name"] not in of["Repo"]],
        "accounts": [a for a in accounts.values() if a["key"] not in of["Account"] and a["key"] not in {s["key"] for s in split}],
        "zones": [z for z in zones if z["name"] not in of["Zone"]],
    }
    crossings = [] if not workspaces else [
        {**c, "from": of["Repo"].get(c["caller"]), "to": of["Repo"].get(c["callee"])}
        for c in rows("MATCH (f:File)-[c:CALLS]->(r:Repo) RETURN f.repo AS caller, f.path AS file, f.test AS test, f.probe AS probe, "
                      "r.name AS callee, c.app AS app, c.evidence AS evidence, c.via AS via, c.basis AS basis, c.confidence AS confidence "
                      "ORDER BY caller, file, callee, app")
        if of["Repo"].get(c["caller"]) != of["Repo"].get(c["callee"])]
    return {"workspaces": workspaces, "of": of, "unassigned": unassigned, "split": split, "crossings": crossings}


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def stated(held: dict) -> str | None:
    """The statement an assignment rests on, in the words account/stated.json is printed in. None when it rests on none."""
    return f"{held['stated_by']} said on {held['stated_on']}: \"{held['stated_text']}\"" if held.get("stated_text") else None


def unassigned_names(seen: dict) -> list[str]:
    """What the store holds that no workspace claims, in words."""
    u = seen["unassigned"]
    return ([f"repository {r}" for r in u["repos"]] + [f"account {a['service']} {a['org']}" for a in u["accounts"]]
            + [f"zone {z['name']}" for z in u["zones"]])


def summary(seen: dict) -> str:
    """What a sync did, for the scan to print: one line, and one more for each thing that needs a look."""
    if not seen["workspaces"]:
        return f"workspaces: none ({MAPPING.name} names none)"
    parts = []
    for w in seen["workspaces"]:
        holds = [_count(len(w["repos"]), "repository", "repositories")]
        holds += [_count(len(w["accounts"]), "account", "accounts")] if w["accounts"] else []
        holds += [_count(len(w["zones"]), "zone", "zones")] if w["zones"] else []
        said = sum(1 for h in w["held"] if h.get("stated_text"))
        parts.append(f"{label(w)} {', '.join(holds)}" + (f" ({said} of these on a statement, not a read)" if said else ""))
    loose = unassigned_names(seen)
    crossing = sorted({(c["caller"], c["callee"]) for c in seen["crossings"]})
    lines = [f"workspaces: {len(seen['workspaces'])} from {MAPPING.name} ({'; '.join(parts)}); "
             f"unassigned: {', '.join(loose) or 'nothing'}; {_count(len(crossing), 'pair of repositories calls', 'pairs of repositories call')} across workspaces"]
    for w in seen["workspaces"]:
        for kind, text in (("missing", "named in the file, not in the store"), ("not_scanned", "matched by a pattern, not scanned into the store"),
                           ("conflicts", "claimed twice")):
            if w[kind]:
                lines.append(f"  {w['key']}: {text}: {', '.join(w[kind])}")
    lines += [f"  not used, {p}" for p in seen.get("problems", [])]
    return "\n".join(lines)


def main() -> None:
    import relate
    ap = argparse.ArgumentParser(prog="workspaces", description=__doc__.splitlines()[0])
    ap.add_argument("--store", type=Path, required=True, help="the store to fold workspaces.toml into (one writer at a time)")
    args = ap.parse_args()
    conn = relate.connect(str(args.store))
    print(summary(sync(conn)))
    conn.close()


if __name__ == "__main__":
    main()
