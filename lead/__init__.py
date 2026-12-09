"""Grow a store from one lead. The interface is in lead/README.md.

The journal is the source and the store is what it produces: `follow` checks a move, appends one line to
the run's journal and rebuilds the store from the whole journal. Repositories are parsed as data; nothing
in them is run. Account and DNS reads are only ever the saved files under account/snapshots/ (and, for a
constructed example, fixtures/accounts/, labelled as constructed), and public DNS reads the saved files
under resolve/reads/. Those are the default World; an investigation (investigations.py) has its own.
"""
from __future__ import annotations

import glob
import json
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import relate

import connectors
import memory
import resolve
from account import SNAPSHOTS, provenance
from account import sync as sync_account
from scan.build import load_links, load_repos, quiet
from scan.load import load_seed, open_fresh
from scan.repo import FLY_APP, FLY_CONFIG, walk
from scan.seed import DEFAULT_SEED, Seed

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "runs"
CONSTRUCTED = ROOT / "fixtures" / "accounts"
DEFAULT_STORE = "grown.live"
ON_DISK = ("demo-repos/*", "fixtures/*/*")
PROTECTED = (ROOT / "stack.rl", ROOT / "stack.live", memory.JOURNAL)
HOPS = "[:ROUTES_TO|SERVES|HOSTED_ON]"
ORDER = {"repo": 0, "app": 1, "zone": 2, "account": 3, "host": 4, "question": 5}
KIND_WORDS = {"repo": "repository", "app": "called app", "zone": "DNS zone", "account": "account read", "host": "hostname",
              "resolution": "public DNS read", "question": "open question"}
ACCOUNT_WORDS = {"fly": "Fly.io organisation", "vercel": "Vercel team", "cloudflare": "Cloudflare account"}


class Refused(Exception):
    """A move the checks did not let through. The message says why."""


# ---- what is on disk

def shown(path: Path) -> str:
    """A path as it is printed and journalled: relative to this folder when it is inside it."""
    path = Path(path).resolve()
    return path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else str(path)


@dataclass(frozen=True)
class World:
    """Where a run may look: the folders its repositories are found in, and the folders its saved reads are read from.

    The default is this repository's own folders, as the command line has always used them. An investigation
    (investigations.py, for serve.py --data) has its own: its folder and fixtures/, and never account/snapshots/
    or demo-repos/, which hold the owner's real account reads and cloned private repositories.
    """
    repos: tuple[str, ...]      # glob patterns, absolute, each matching repository directories
    accounts: tuple[Path, ...]  # folders of saved account reads, real reads before a constructed example's
    dns: Path                   # the folder of saved public DNS reads

    def described(self) -> str:
        return ", ".join(shown(Path(p)) for p in self.repos)


DEFAULT_WORLD = World(repos=tuple(str(ROOT / p) for p in ON_DISK), accounts=(SNAPSHOTS, CONSTRUCTED), dns=resolve.READS)


def on_disk(world: World = DEFAULT_WORLD) -> dict[str, Path]:
    """Repositories that can be found: by default directories under demo-repos/ and fixtures/*/. A name two directories share is left out."""
    seen: dict[str, list[Path]] = {}
    for pattern in world.repos:
        for folder in sorted(p for p in map(Path, glob.glob(pattern)) if p.is_dir() and not p.name.startswith(".")):
            seen.setdefault(folder.name, []).append(folder)
    return {name: where[0] for name, where in seen.items() if len(where) == 1}


def constructed(path: Path | str) -> bool:
    return (ROOT / path).resolve().is_relative_to(ROOT / "fixtures")


def labelled(name: str, path: Path | str | None) -> str:
    return f"{name} (a constructed example)" if path is not None and constructed(path) else name


def declared_on_disk(app: str, world: World = DEFAULT_WORLD) -> tuple[list[tuple[str, str, int]], int]:
    """Repositories on disk whose deploy files declare the Fly app: (repository, file, line). Files are parsed, nothing is run."""
    found, repos = [], on_disk(world)
    for name, root in repos.items():
        for path in (p for p in walk(root) if FLY_CONFIG.match(p.name)):
            text = path.read_text(encoding="utf-8", errors="replace")
            m = FLY_APP.search(text)
            if m and m.group(1) == app:
                found.append((name, path.relative_to(root).as_posix(), text.count("\n", 0, m.start()) + 1))
    return found, len(repos)


def saved_reads(world: World = DEFAULT_WORLD) -> list[dict]:
    """The saved account reads, each with the name of its file and its path: real reads, then a constructed example's."""
    reads = [{**json.loads(p.read_text()), "file": p.name, "path": shown(p)}
             for folder in world.accounts for p in sorted(Path(folder).glob("*.json"))]
    names = [r["file"] for r in reads]
    if len(set(names)) < len(names):
        raise Refused(f"two saved reads share a file name ({', '.join(sorted({n for n in names if names.count(n) > 1}))}); a move names a read by its file")
    return reads


def kept(read: dict) -> str:
    """How a folded-in read is described: saved from an account, or written for a constructed example."""
    return "a constructed read; no account was read" if read.get("constructed") else "a saved read; no new read was made"


def zone_of(host: str, reads: list[dict]) -> tuple[str, dict | None]:
    """The zone a hostname falls in: a zone a saved DNS read holds, else its last two labels and no read."""
    host = host.lower().rstrip(".")
    held = [(z["name"], r) for r in reads for z in r.get("zones", []) if host == z["name"] or host.endswith("." + z["name"])]
    if held:
        return max(held, key=lambda zr: len(zr[0]))
    return ".".join(host.split(".")[-2:]), None


# ---- the journal and the store

def check_targets(store: Path, journal: Path | None = None) -> None:
    for path in (store, journal):
        if path is not None and any(Path(path).resolve() == p.resolve() for p in PROTECTED):
            raise Refused(f"{shown(path)} is not written by lead; a grown store is its own directory (default {DEFAULT_STORE}) and each run has its own journal under runs/")
    if Path(store).suffix == ".rl":
        raise Refused(f"{shown(store)}: a grown store is a directory store, so that a live reader can follow it (e.g. {DEFAULT_STORE})")


def read_journal(path: Path) -> list[dict]:
    return memory.read_journal(Path(path))


def moves_of(entries: list[dict]) -> list[dict]:
    return [e for e in entries if e["op"] in ("lead", "move")]


def journal_of(store: Path) -> Path:
    """The run's journal, as the store itself records it on its first move."""
    if not (Path(store) / "manifest.json").is_file():
        raise Refused(f"no store at {shown(store)}; start one: uv run python -m lead start repo <name> --store {shown(store)}")
    conn = relate.connect(str(store), read_only=True)
    try:
        row = next(iter(conn.execute("MATCH (m:Move {id: 'm0'}) RETURN m.journal AS journal")), None)
    finally:
        conn.close()
    if row is None:
        raise Refused(f"{shown(store)} was not grown from a lead (it holds no first move); start one with: uv run python -m lead start")
    return ROOT / row["journal"]


def build(store: Path, entries: list[dict], journal: Path, record: Path | None = None, world: World = DEFAULT_WORLD) -> None:
    """Rebuild the store from the journal: seed, repositories followed, saved reads followed, memory, then the moves themselves.

    `journal` is where the memory appends the questions the store raises; `record` is the path written on the
    first move as the run's journal (the same file, except in a replay, which appends to a copy). `world` is where
    the saved reads the moves name are found.
    """
    seed = Seed.load(DEFAULT_SEED)
    moves = moves_of(entries)
    conn = open_fresh(Path(store))
    try:
        load_seed(conn, seed)
        scanned = load_repos(conn, seed, [ROOT / m["path"] for m in moves if m.get("path")], say=quiet)
        load_links(conn, scanned, say=quiet)
        with tempfile.TemporaryDirectory() as tmp:
            for snap in _followed_reads(moves, world):
                snap.pop("path", None)
                (Path(tmp) / snap.pop("file")).write_text(json.dumps(snap))
            sync_account(conn, seed, folder=Path(tmp), stated=Path(tmp) / "no-statements.json")
        resolve.sync(conn, seed, folder=world.dns, only={m["target"] for m in moves if m.get("move") == "resolve-host"})
        connectors.sync(conn)
        memory.sync(conn, seed, journal=Path(journal))
        _write_moves(conn, moves, shown(record or journal))
    finally:
        conn.close()


def _followed_reads(moves: list[dict], world: World = DEFAULT_WORLD) -> list[dict]:
    """The saved reads the moves folded in. A DNS read is cut down to the zones that were followed."""
    reads = {r["file"]: r for r in saved_reads(world)}
    out: dict[str, dict] = {}
    for m in moves:
        if m.get("move") == "read-account" and "projects" in m:
            # a Vercel read covers only the projects something named leads to, so only those are folded in
            snap = out.setdefault(m["snapshot"], {**reads[m["snapshot"]], "projects": []})
            snap["projects"] = snap["projects"] + [x for x in reads[m["snapshot"]]["projects"]
                                                   if x["name"] in m["projects"] and x not in snap["projects"]]
        elif m.get("move") == "read-account":
            out[m["snapshot"]] = dict(reads[m["snapshot"]])
        elif m.get("move") == "read-zone":
            snap = out.setdefault(m["snapshot"], {**reads[m["snapshot"]], "zones": [], "pages": []})
            snap["zones"] = snap["zones"] + [z for z in reads[m["snapshot"]]["zones"] if z["name"] == m["target"]]
    return list(out.values())


def _write_moves(conn, moves: list[dict], journal: str) -> None:
    conn.execute("CREATE CONSTRAINT move_id IF NOT EXISTS FOR (n:Move) REQUIRE n.id IS UNIQUE")
    rows = [{"id": m["id"], "n": int(m["id"][1:]), "kind": "lead" if m["op"] == "lead" else m["move"],
             "target": m.get("target") or m.get("value"), "frontier": m.get("frontier"), "why": m.get("why"),
             "evidence": m.get("evidence") or [], "on": m["on"], "nothing": bool(m.get("nothing")), "path": m.get("path"),
             "found": m.get("found") or [], "journal": journal if m["op"] == "lead" else None,
             "lead_kind": m.get("kind") if m["op"] == "lead" else None, "lead_value": m.get("value"),
             "read": m.get("read"), "note": m.get("note")} for m in moves]
    conn.execute("UNWIND $rows AS r MERGE (m:Move {id: r.id}) SET m += r", {"rows": rows})
    conn.execute("UNWIND $rows AS r MATCH (a:Move {id: r.id}), (b:Move {id: r.from}) MERGE (a)-[:FROM]->(b)",
                 {"rows": [{"id": m["id"], "from": m["from"]} for m in moves if m.get("from")]})
    found = {"Repo": ("name", []), "Zone": ("name", []), "Account": ("key", []), "Resolution": ("name", [])}
    for m in moves:
        why = "; ".join(m.get("evidence") or []) or m.get("why")
        if m.get("path"):
            found["Repo"][1].append({"id": m["id"], "key": Path(m["path"]).name, "evidence": why})
        if m.get("move") == "read-zone":
            found["Zone"][1].append({"id": m["id"], "key": m["target"], "evidence": why})
        if m.get("move") in ("read-zone", "read-account"):
            found["Account"][1].append({"id": m["id"], "key": m["account"], "evidence": why})
        if m.get("move") == "resolve-host":
            found["Resolution"][1].append({"id": m["id"], "key": m["target"], "evidence": why})
    for label, (prop, edges) in found.items():  # labels cannot be parameters; this is a fixed table
        if edges:
            conn.execute(f"UNWIND $rows AS r MATCH (m:Move {{id: r.id}}), (x:{label} {{{prop}: r.key}}) "
                         "MERGE (m)-[f:FOUND]->(x) SET f.evidence = r.evidence", {"rows": edges})
    searched = [{"id": m["id"], "key": f"fly:{m['target']}", "on": m["on"], "note": m.get("note")}
                for m in moves if m.get("move") == "find-app" and m.get("nothing")]
    if searched:
        conn.execute("UNWIND $rows AS r MATCH (m:Move {id: r.id}), (a:CalledApp {key: r.key}) "
                     "MERGE (m)-[s:SEARCHED]->(a) SET s.on = r.on, s.note = r.note", {"rows": searched})


def counts(store: Path) -> dict:
    """What a store holds, for saying what a move added and for comparing two stores."""
    conn = relate.connect(str(store), read_only=True)
    try:
        q = lambda cypher: [dict(r) for r in conn.execute(cypher)]
        names = lambda cypher: sorted(r["name"] for r in q(cypher))
        reached = ("MATCH (x)-[:USES|DEPLOYS_TO|FRONTED_BY|RUNS_ON]->(s:Service) WHERE s.kind <> 'unknown' "
                   "AND (NOT x:File OR (NOT x.test AND NOT x.probe)) ")
        return {
            "nodes": q("MATCH (n) RETURN count(n) AS n")[0]["n"],
            "relationships": q("MATCH ()-[r]->() RETURN count(r) AS n")[0]["n"],
            "labels": {r["label"]: r["n"] for r in q("MATCH (n) RETURN labels(n)[0] AS label, count(n) AS n")},
            "repos": names("MATCH (r:Repo) RETURN r.name AS name"),
            "services": names(reached + "RETURN DISTINCT s.name AS name"),
            "organisations": names(reached + f"MATCH (s)-{HOPS}->{{0,3}}(:Service)-[:OPERATED_BY]->(o:Org) RETURN DISTINCT o.name AS name"),
            "accounts": names("MATCH (c:Account) RETURN c.service + ' ' + c.org AS name"),
            "zones": names("MATCH (z:Zone) RETURN z.name AS name"),
            "resolutions": names("MATCH (n:Resolution) RETURN n.name AS name"),
            "deployments": names("MATCH (d:Deployment) RETURN d.name AS name"),
            "calls": sorted({f"{r['a']} -> {r['b']}" for r in q("MATCH (f:File)-[:CALLS]->(r:Repo) RETURN DISTINCT f.repo AS a, r.name AS b")}),
            "questions": q("MATCH (q:Question {status: 'open'}) RETURN count(q) AS n")[0]["n"],
        }
    finally:
        conn.close()


# ---- the frontier

def frontier(store: Path, include_closed: bool = False, world: World = DEFAULT_WORLD) -> list[dict]:
    """What could be followed next, read from the graph, ranked."""
    conn = relate.connect(str(store), read_only=True)
    try:
        return _frontier(conn, shown(store), include_closed, world)
    finally:
        conn.close()


def _frontier(conn, store: str, include_closed: bool, world: World = DEFAULT_WORLD) -> list[dict]:
    q = lambda cypher, **params: [dict(r) for r in conn.execute(cypher, params)]
    lead = next(iter(q("MATCH (m:Move {id: 'm0'}) RETURN m.lead_kind AS kind, m.lead_value AS value")), None)
    if lead is None:
        raise Refused(f"{store} was not grown from a lead; start one with: uv run python -m lead start")
    repos = {r["name"] for r in q("MATCH (r:Repo) RETURN r.name AS name")}
    found_by = {(r["label"], r["key"]): r["id"] for r in q(
        "MATCH (m:Move)-[:FOUND]->(x) RETURN labels(x)[0] AS label, coalesce(x.name, x.key) AS key, m.id AS id ORDER BY m.n DESC")}
    disk, reads, behind = on_disk(world), saved_reads(world), _behind(conn)
    entries: list[dict] = []

    def add(kind: str, name: str, move: str | None, why: str, evidence: list[str], origin: str | None, rests: int = 0, **more) -> None:
        entry = {"id": f"{kind}:{name}", "kind": kind, "move": move, "follow": move is not None and move != "memory", "why": why,
                 "evidence": evidence, "rests": rests, "from": origin, "searched": False, **more}
        entry["command"] = entry.get("command") or (f"uv run python -m lead follow {entry['id']} --store {store}" if entry["follow"] else None)
        if not any(e["id"] == entry["id"] for e in entries):
            entries.append(entry)

    # 1. repositories: the one the lead names, and those an account read shows something built from
    if lead["kind"] == "repo" and lead["value"] not in repos:
        path = disk.get(lead["value"])
        add("repo", lead["value"], "scan-repo" if path else None,
            f"the lead names it; on disk at {shown(path)}" + (" (a constructed example)" if constructed(path) else "") if path
            else "the lead names it; no repository of that name is on disk, and nothing is cloned", [], "m0", path=shown(path) if path else None)
    for d in q("MATCH (c:Account)-[:RUNS]->(d:Deployment) WHERE d.built_from IS NOT NULL "
               "RETURN d.name AS app, d.kind AS kind, d.built_from AS built_from, d.built_from_basis AS basis, d.read AS read, "
               "c.key AS account, c.service AS service, c.org AS org, c.constructed AS constructed, d.status AS status ORDER BY app"):
        name = d["built_from"].split("/")[-1]
        if name in repos:
            continue
        path = disk.get(name)
        what = f"the {d['service']} {'project' if d['kind'] == 'project' else 'app'} {d['app']}"
        saw = f"{what} is built from {d['built_from']}" + (f", per {d['basis']}" if d["basis"] else ", per its running image") + \
              f" ({'constructed read' if d['constructed'] else 'read'} of {d['org']}, {d['read']})"
        add("repo", name, "scan-repo" if path else None,
            f"{saw}; a repository of that name is on disk at {shown(path)}" if path
            else f"{saw}; no repository of that name is on disk, and nothing is cloned",
            [f"account read {d['account']}, {d['read']}"], found_by.get(("Account", d["account"])), path=shown(path) if path else None)

    # 2. apps that a scanned file names and no scanned repository deploys
    for a in q("MATCH (f:File)-[c:CALLS_APP]->(a:CalledApp) OPTIONAL MATCH (m:Move)-[s:SEARCHED]->(a) "
               "RETURN a.name AS app, a.host AS host, collect(DISTINCT {repo: f.repo, file: f.path, key: f.key, evidence: c.evidence, via: c.via, "
               "aside: f.test OR f.probe}) AS files, max(s.on) AS searched_on, max(s.note) AS note ORDER BY app"):
        files = sorted(a["files"], key=lambda f: (f["aside"], f["repo"], f["file"]))
        callers = sorted({f["repo"] for f in files})
        origin = min((found_by[("Repo", r)] for r in callers if ("Repo", r) in found_by), key=lambda i: int(i[1:]), default=None)
        counted = [f for f in files if not f["aside"]]
        why = f"{', '.join(callers)} name{'s' if len(callers) == 1 else ''} {a['host']} and no scanned repository deploys that app " \
              f"({len(files)} file{'s' if len(files) != 1 else ''}" + \
              (f", {len(files) - len(counted)} of them tests, benchmarks or spikes" if len(counted) < len(files) else "") + ")"
        if a["searched_on"]:
            why += f"; searched on {a['searched_on']}: {a['note']}"
        add("app", a["app"], "find-app", why, [f"{f['repo']} {f['evidence']} ({f['via']})" for f in files],
            origin, len(behind({f["key"] for f in counted})), searched=bool(a["searched_on"]))

    # 3. DNS zones: the lead's own, and those a hostname in the graph falls in
    zones = {z["name"] for z in q("MATCH (z:Zone) RETURN z.name AS name")}
    hosts = [(lead["value"], "the lead names it", "m0")] if lead["kind"] == "host" else []
    hosts += [(h, f"the {d['service']} {'project' if d['kind'] == 'project' else 'app'} {d['app']} holds the name {h} "
                  f"({'constructed read' if d['constructed'] else 'read'} of {d['org']}, {d['read']})",
               found_by.get(("Account", d["account"])))
              for d in q("MATCH (c:Account)-[:RUNS]->(d:Deployment) RETURN d.name AS app, d.kind AS kind, d.hostnames AS hostnames, d.read AS read, "
                         "c.key AS account, c.service AS service, c.org AS org, c.constructed AS constructed ORDER BY app") for h in d["hostnames"] or []]
    for host, because, origin in hosts:
        zone, read = zone_of(host, reads)
        if zone in zones or (read is None and origin != "m0"):
            continue  # a name under a provider's own domain (x.vercel.app) is not a zone anybody holds a read of
        held = sorted(z["name"] for r in reads for z in r.get("zones", []))
        add("zone", zone, "read-zone" if read else None,
            f"{because}; a {'constructed' if read.get('constructed') else 'saved'} DNS read of the zone {zone} is held ({read['service']}, {provenance(read)})" if read
            else f"{because}; no read of this zone is held (the saved reads hold {', '.join(held) or 'none'})",
            [read["path"]] if read else [], origin, snapshot=read["file"] if read else None)

    # 4. saved reads of platform accounts that something in the graph points into
    accounts = {a["key"] for a in q("MATCH (c:Account) RETURN c.key AS key")}
    folded = {(d["account"], d["name"]) for d in q("MATCH (c:Account)-[:RUNS]->(d:Deployment) RETURN c.key AS account, d.name AS name")}
    declared = q("MATCH (r:Repo)-[:HAS_ASSET]->(a:Asset {kind: 'deploy'})-[:OF]->(s:Service) RETURN r.name AS repo, a.name AS app, s.name AS service")
    called = q("MATCH (f:File)-[c:CALLS_APP]->(a:CalledApp) RETURN DISTINCT a.name AS app, f.repo AS repo, c.evidence AS evidence")
    dns = q("MATCH (z:Zone)-[:HAS_HOST]->(h:Host) OPTIONAL MATCH (h)-[:POINTS_TO]->(s:Service) "
            "RETURN h.name AS host, h.target AS target, z.name AS zone, s.name AS service ORDER BY host")
    for read in reads:
        key, service = f"{read['cloud']}:{read['org']}", read["service"]
        # a Fly.io read lists the whole organisation and is folded in once; a Vercel read is folded in project by project
        if read["cloud"] == "cloudflare" or (key in accounts and read["cloud"] != "vercel"):
            continue
        what = f"the {'constructed' if read.get('constructed') else 'saved'} read of the {ACCOUNT_WORDS.get(read['cloud'], service + ' account')} {read['org']} ({provenance(read)})"
        listed = {a["name"]: a for a in read.get("apps", []) + read.get("projects", []) if (key, a["name"]) not in folded}
        reasons: list[tuple[str, str | None]] = []
        led: set[str] = set()
        for d in declared:
            if d["service"] == service and d["app"] in listed:
                reasons.append((f"{d['repo']} declares the {service} app {d['app']}, and {what} lists an app of that name", found_by.get(("Repo", d["repo"]))))
        for c in called:
            if read["cloud"] == "fly" and c["app"] in listed:
                reasons.append((f"{c['repo']} names {c['app']}.fly.dev ({c['evidence']}), and {what} lists an app of that name", found_by.get(("Repo", c["repo"]))))
        for name, item in listed.items():
            built = (item.get("built_from") or "").split("/")[-1]
            if read["cloud"] == "vercel" and (built in repos or (not built and name in repos)):
                led.add(name)
                reasons.append((f"{what} holds the project {name}, built from {item.get('built_from') or 'a repository it does not name'}, and "
                                f"{built or name} is in the graph", found_by.get(("Repo", built or name))))
            names = set(item.get("hostnames") or []) | {x["name"] for x in item.get("domains") or []}
            for h in dns:
                if h["host"] in names or h["target"] in names | {name + ".fly.dev"}:
                    led.add(name)
                    points = f"; its DNS record points at {h['target']}" + (f" ({h['service']})" if h["service"] else "") if h["target"] else ""
                    reasons.append((f"{what} holds the {'project' if read['cloud'] == 'vercel' else 'app'} {name}, which lists the name {h['host']}{points}",
                                    found_by.get(("Zone", h["zone"]))))
        if reasons:
            origin = min((o for _, o in reasons if o), key=lambda i: int(i[1:]), default=None)
            add("account", key, "read-account", reasons[0][0] + (f" (and {len(reasons) - 1} more reason{'s' if len(reasons) > 2 else ''})" if len(reasons) > 1 else ""),
                [read["path"]] + [r.replace(what, "the same read") for r, _ in reasons[1:]], origin, len(reasons),
                snapshot=read["file"], **({"projects": sorted(led)} if read["cloud"] == "vercel" else {}))

    # 5. hostnames the graph holds that a saved public DNS read covers: written in a scanned file, or a name in a zone read
    folded_dns = {r["name"] for r in q("MATCH (n:Resolution) RETURN n.name AS name")}
    dns_reads = {s["host"]: s for s in resolve.saved(world.dns)}
    written: dict[str, list[dict]] = {}
    for f in q("MATCH (f:File)-[u:USES]->(s:Service {kind: 'hosted'}) WHERE u.via STARTS WITH 'host ' AND NOT f.test AND NOT f.probe "
               "RETURN substring(u.via, 5) AS host, f.key AS key, f.repo AS repo, u.evidence AS evidence ORDER BY host, repo, evidence"):
        written.setdefault(f["host"], []).append(f)
    named = {h["host"]: h["zone"] for h in q("MATCH (z:Zone)-[:HAS_HOST]->(h:Host) WHERE NOT h.name STARTS WITH '_' RETURN h.name AS host, z.name AS zone")}
    for host in sorted((set(written) | set(named)) & set(dns_reads) - folded_dns):
        snap, files = dns_reads[host], written.get(host, [])
        callers = sorted({f["repo"] for f in files})
        because = (f"{', '.join(callers)} write{'s' if len(callers) == 1 else ''} {host} ({len(files)} file{'s' if len(files) != 1 else ''})" if files
                   else f"{host} is a name in the zone {named[host]}")
        origin = min((found_by[("Repo", r)] for r in callers if ("Repo", r) in found_by), key=lambda i: int(i[1:]), default=None) \
            or found_by.get(("Zone", named.get(host)))
        add("host", host, "resolve-host", f"{because}; a saved public DNS read of it is held ({snap['by']}, read {snap['read']})",
            [f"{f['repo']} {f['evidence']}" for f in files] + [shown(world.dns / snap["file"])], origin,
            len(behind({f["key"] for f in files})), snapshot=snap["file"])

    # 6. open questions, by how much rests on each
    for qn in _questions(conn, behind, include_closed):
        if not qn["rests"] and not include_closed:
            continue  # a question about a provider nothing found so far reaches: listed with --all
        looked = f"; searched {qn['looks']} time{'s' if qn['looks'] != 1 else ''} already" if qn["looks"] else ""
        closed = "" if qn["status"] == "open" else f" ({qn['status']})"
        add("question", qn["id"], "memory", f"{qn['text']}{closed} ({qn['rests']} file{'s' if qn['rests'] != 1 else ''} rest on it{looked})",
            [], None, qn["rests"], searched=bool(qn["looks"]), question_kind=qn["kind"], status=qn["status"],
            command=f"uv run python -m memory --store {store} show {qn['id']}")

    entries.sort(key=lambda e: (e["searched"], not e["follow"] and e["kind"] != "question", ORDER[e["kind"]], -e["rests"], e["id"]))
    return [{"rank": n, **e} for n, e in enumerate(entries, 1)]


def _behind(conn):
    """Counts the files that rest on a set of files: themselves and every file that reaches them through imports. Tests and probes are left out."""
    importers: dict[str, set[str]] = {}
    for r in conn.execute("MATCH (a:File)-[:IMPORTS]->(b:File) WHERE NOT a.test AND NOT a.probe RETURN a.key AS a, b.key AS b"):
        importers.setdefault(r["b"], set()).add(r["a"])

    def behind(keys: set[str]) -> set[str]:
        seen, todo = set(keys), list(keys)
        while todo:
            for up in importers.get(todo.pop(), ()):
                if up not in seen:
                    seen.add(up)
                    todo.append(up)
        return seen
    return behind


def _questions(conn, behind, include_closed: bool) -> list[dict]:
    """The questions in the store's memory, each with the number of files that rest on what it asks about."""
    live = "NOT f.test AND NOT f.probe"
    base: dict[str, set[str]] = {}
    for cypher in (
        f"MATCH (q:Question)-[:ABOUT]->(a:Asset)-[:OF]->(s:Service) MATCH (f:File {{repo: a.repo}}) "
        f"WHERE {live} AND (a.kind = 'deploy' OR EXISTS {{ (f)-[:USES]->(s) }}) RETURN q.id AS id, collect(DISTINCT f.key) AS files",
        f"MATCH (q:Question)-[:ABOUT]->(o:Org)<-[:OPERATED_BY]-(:Service)<-{HOPS}-{{0,3}}(s:Service)<-[:USES]-(f:File) "
        f"WHERE {live} RETURN q.id AS id, collect(DISTINCT f.key) AS files",
        f"MATCH (q:Question)-[:ABOUT]->(:Service)<-{HOPS}-{{0,3}}(s:Service)<-[:USES]-(f:File) "
        f"WHERE {live} RETURN q.id AS id, collect(DISTINCT f.key) AS files",
        f"MATCH (q:Question {{kind: 'operator'}})-[:ABOUT]->(r:Repo) MATCH (f:File {{repo: r.name}})-[u:USES]->(:Service) "
        f"WHERE {live} AND u.via = q.subject RETURN q.id AS id, collect(DISTINCT f.key) AS files",
    ):
        for r in conn.execute(cypher):
            base.setdefault(r["id"], set()).update(r["files"])
    return [{**dict(r), "rests": len(behind(base.get(r["id"], set())))} for r in conn.execute(
        "MATCH (q:Question) WHERE $all OR q.status = 'open' RETURN q.id AS id, q.kind AS kind, q.text AS text, q.status AS status, "
        "coalesce(q.looks, 0) AS looks ORDER BY toInteger(substring(q.id, 1))", {"all": include_closed})]


# ---- the commands

def start(kind: str, value: str, store: Path, journal: Path, force: bool = False, today: str | None = None,
          world: World = DEFAULT_WORLD) -> dict:
    check_targets(store, journal)
    if kind not in ("repo", "host"):
        raise Refused("a lead is a repo (a directory name on disk) or a host (a domain)")
    if kind == "repo" and value not in on_disk(world):
        raise Refused(f"no repository named {value!r} is on disk under {world.described().replace(', ', ' or ')}; nothing is cloned")
    if journal.exists() and not force:
        raise Refused(f"{shown(journal)} already holds a run; choose another --journal, or pass --force to start it over")
    journal.parent.mkdir(parents=True, exist_ok=True)
    journal.write_text("")
    entry = memory.append({"op": "lead", "id": "m0", "kind": kind, "value": value.lower() if kind == "host" else value,
                           "on": today or date.today().isoformat()}, journal)
    build(store, [entry], journal, world=world)
    return entry


def follow(frontier_id: str, store: Path, today: str | None = None, world: World = DEFAULT_WORLD) -> dict:
    """Make one move. Returns the journal entry, with `before` and `after` counts and the frontier it left."""
    check_targets(store)
    journal = journal_of(store)
    check_targets(store, journal)
    before = frontier(store, world=world)
    entry = next((e for e in before if e["id"] == frontier_id), None)
    if entry is None:
        raise Refused(f"{frontier_id} is not on the frontier of {shown(store)} (list it: uv run python -m lead frontier --store {shown(store)})")
    if entry["kind"] == "question":
        raise Refused(f"{frontier_id} is not followed by lead; use: {entry['command']}")
    if not entry["follow"]:
        raise Refused(f"{frontier_id}: {entry['why']}")
    if entry["searched"]:
        raise Refused(f"{frontier_id} was already searched and no repository on disk declares it: {entry['why']}")
    entries = read_journal(journal)
    move = {"op": "move", "id": f"m{len(moves_of(entries))}", "move": entry["move"], "target": frontier_id.split(":", 1)[1],
            "frontier": frontier_id, "from": entry["from"], "why": entry["why"], "evidence": entry["evidence"],
            "on": today or date.today().isoformat()}
    said: list[str] = []
    if entry["move"] == "scan-repo":
        move["path"] = entry["path"]
    elif entry["move"] == "find-app":
        declared, searched = declared_on_disk(move["target"], world)
        disk = on_disk(world)
        said.append(f"searched the deploy files of {searched} repositories on disk ({world.described()}); nothing was run")
        if len({repo for repo, _, _ in declared}) == 1:
            repo, file, line = declared[0]
            move["path"] = shown(disk[repo])
            move["evidence"] = entry["evidence"] + [f"{move['path']}/{file}:{line} declares the Fly app {move['target']}"]
            said.append(f"found: {move['path']}/{file}:{line} declares the Fly app {move['target']}")
        else:
            move["nothing"] = True
            move["note"] = (f"no repository on disk declares the Fly app {move['target']} ({searched} searched)" if not declared else
                            f"{len(declared)} files on disk declare the Fly app {move['target']} ({', '.join(sorted({r for r, _, _ in declared}))}); "
                            "which repository is behind the address is not known, so none was scanned")
            said.append(f"found nothing: {move['note']}. Nobody has looked beyond the disk")
    elif entry["move"] in ("read-zone", "read-account"):
        read = next(r for r in saved_reads(world) if r["file"] == entry["snapshot"])
        move.update(snapshot=read["file"], read=read["read"], account=f"{read['cloud']}:{read['org']}")
        what = f"the zone {move['target']} from" if entry["move"] == "read-zone" else "all of"
        if "projects" in entry:
            move["projects"] = entry["projects"]
            what = f"the project{'s' if len(entry['projects']) != 1 else ''} {', '.join(entry['projects'])} from"
        said.append(f"folded in {what} {read['path']}: {read['service']} {read['org']}, {provenance(read)} ({kept(read)})")
    elif entry["move"] == "resolve-host":
        snap = next(s for s in resolve.saved(world.dns) if s["file"] == entry["snapshot"])
        move.update(snapshot=snap["file"], read=snap["read"])
        said.append(f"folded in {shown(world.dns / snap['file'])}: {snap['by']}, read {snap['read']} (a saved read; no new read was made)")
        said.append(f"it shows: {resolve.summary(snap, Seed.load(DEFAULT_SEED))}")
    if move.get("path"):
        move["found"] = [Path(move["path"]).name]
    was = counts(store)
    memory.append(move, journal)
    build(store, entries + [move], journal, world=world)
    after = frontier(store, world=world)
    return {"move": move, "said": said, "before": was, "after": counts(store),
            "new_frontier": [e["id"] for e in after if e["id"] not in {b["id"] for b in before}]}


def replay(journal: Path, store: Path, world: World = DEFAULT_WORLD) -> dict:
    """Rebuild a store from a journal. The journal is read and not written: the memory appends to a copy."""
    check_targets(store)
    if not Path(journal).is_file():
        raise Refused(f"no journal at {shown(journal)}")
    entries = read_journal(journal)
    if not entries or entries[0].get("op") != "lead":
        raise Refused(f"{shown(journal)} does not begin with a lead; it is not a run's journal")
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / Path(journal).name
        copy.write_text(Path(journal).read_text(encoding="utf-8"), encoding="utf-8")
        build(store, entries, copy, record=journal, world=world)
        added = len(read_journal(copy)) - len(entries)
    return {"moves": len(moves_of(entries)) - 1, "counts": counts(store), "questions_not_in_journal": added}


def trail(name: str, store: Path) -> dict:
    """The path from the first lead to a named thing: the moves that found it, in order, each with its evidence."""
    conn = relate.connect(str(store), read_only=True)
    try:
        q = lambda cypher, **params: [dict(r) for r in conn.execute(cypher, params)]
        moves = {m["id"]: m for m in q("MATCH (m:Move) OPTIONAL MATCH (m)-[:FROM]->(b:Move) RETURN m.id AS id, m.n AS n, m.kind AS kind, "
                                       "m.target AS target, m.why AS why, m.evidence AS evidence, m.on AS on, m.nothing AS nothing, "
                                       "m.note AS note, m.lead_kind AS lead_kind, m.path AS path, b.id AS from")}
        found = q("MATCH (m:Move)-[f:FOUND]->(x) WHERE x.name = $name OR x.key = $name OR x.org = $name "
                  "RETURN labels(x)[0] AS label, coalesce(x.name, x.key) AS key, m.id AS id ORDER BY m.n", name=name)
        reached: list[dict] = []
        if found:
            what, ends = f"{name} ({KIND_WORDS.get(found[0]['label'].lower(), found[0]['label'].lower())})", [found[0]["id"]]
        else:
            # a service or an organisation: every repository that reaches it, with the file and line that does
            reached = q(
                f"MATCH (s0:Service)-{HOPS}->{{0,3}}(s:Service) WHERE s.name = $name OR EXISTS {{ (s)-[:OPERATED_BY]->(:Org {{name: $name}}) }} "
                "MATCH (f:File)-[u:USES]->(s0) WHERE NOT f.test AND NOT f.probe "
                "RETURN f.repo AS repo, f.path AS file, u.evidence AS evidence, u.via AS via, s0.name AS first, s.name AS service "
                "ORDER BY repo, file", name=name)
            reached += q(
                f"MATCH (r:Repo)-[d:DEPLOYS_TO|FRONTED_BY|RUNS_ON]->(s0:Service)-{HOPS}->{{0,3}}(s:Service) "
                "WHERE s.name = $name OR EXISTS { (s)-[:OPERATED_BY]->(:Org {name: $name}) } "
                "RETURN r.name AS repo, null AS file, d.evidence AS evidence, toLower(type(d)) AS via, s0.name AS first, s.name AS service "
                "ORDER BY repo", name=name)
            if not reached:
                known = q("MATCH (x) WHERE (x:Service OR x:Org) AND x.name = $name RETURN labels(x)[0] AS label", name=name)
                raise Refused(f"{name} is in the provider knowledge and nothing found so far reaches it" if known else
                              f"nothing named {name!r} is in {shown(store)}")
            finder = {r["key"]: r["id"] for r in q("MATCH (m:Move)-[:FOUND]->(x:Repo) RETURN x.name AS key, m.id AS id")}
            ends = sorted({finder[r["repo"]] for r in reached if r["repo"] in finder}, key=lambda i: int(i[1:]))
            what = name
        on_path: set[str] = set()
        for end in ends:
            while end and end not in on_path:
                on_path.add(end)
                end = moves[end]["from"]
        return {"name": what, "reached": reached, "moves": sorted((moves[i] for i in on_path), key=lambda m: m["n"])}
    finally:
        conn.close()
