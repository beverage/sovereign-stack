"""Grow a store from one lead. The interface is in lead/README.md.

The journal is the source and the store is what it produces: `follow` checks a move, appends one line to
the run's journal and rebuilds the store from the whole journal. Repositories are parsed as data; nothing
in them is run. In the default World, account and DNS reads are only ever the saved files under
account/snapshots/ (and, for a constructed example, fixtures/accounts/, labelled as constructed), public DNS
reads the saved files under resolve/reads/, and nothing is downloaded.

A run with a folder of its own (run_world: an investigation, or `start github`) can do two things more, and
only when a move is followed: download a public GitHub repository into the folder (github.py: checked, within
limits, nothing in it run), and make a new public DNS read of a hostname, saved into the folder. The journal
records both, and a replay reads what was saved and never touches the network.

A simulated workspace (run_world with a scenario, `start workspace`) starts from the connectors attached to it
(investigations.attach) instead of one lead. Its GitHub and Cloudflare are fakes that answer at the wire (sim/), read
by the same readers as the real ones: `list-repos` lists the owner's repositories, `scan-repo` downloads one, and
`read-account` reads the Cloudflare account live and saves the read in the folder, so a replay folds in the file.
"""
from __future__ import annotations

import glob
import json
import re
import tempfile
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

import relate

import connectors
import github
import memory
import resolve
import sim
from account import SNAPSHOTS, provenance
from account import aws as aws_reader
from account import cloudflare as cloudflare_reader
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
HOPS = "[:ROUTES_TO|SERVES|HOSTED_ON|NAMED_UNDER]"  # as queries.HOPS: routes, and the registry a hostname is named under
ORDER = {"owner": -1, "repo": 0, "app": 1, "zone": 2, "account": 3, "host": 4, "question": 5}
KIND_WORDS = {"owner": "GitHub owner", "repo": "repository", "app": "called app", "zone": "DNS zone", "account": "account read", "host": "hostname",
              "resolution": "public DNS read", "question": "open question"}
ACCOUNT_WORDS = {"fly": "Fly.io organisation", "vercel": "Vercel team", "cloudflare": "Cloudflare account", "aws": "AWS account"}


class Refused(Exception):
    """A move the checks did not let through. The message says why."""


class KeyRefused(Refused):
    """The provider (Mistral, Anthropic or OpenAI) refused the key a visitor pasted: the page offers a field for another."""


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
    folder: Path | None = None  # the run's own folder: public GitHub repositories are downloaded into its repos/. None: nothing is downloaded
    live_dns: bool = False      # resolve-host makes a new public DNS read when none is saved, and saves it into `dns`. False: saved reads only
    sim: str | None = None      # a simulated scenario (sim/): its GitHub and Cloudflare are read at their fakes, and its connectors are the starting points

    def described(self) -> str:
        return ", ".join(shown(Path(p)) for p in self.repos)


DEFAULT_WORLD = World(repos=tuple(str(ROOT / p) for p in ON_DISK), accounts=(SNAPSHOTS, CONSTRUCTED), dns=resolve.READS)


def run_world(folder: Path, live: bool = True, sim_name: str | None = None) -> World:
    """A run with a folder of its own: its repos/ and reads/, and the constructed examples under fixtures/.

    It never reaches account/snapshots/ or demo-repos/, which hold the owner's real account reads and cloned private
    repositories. Repositories downloaded from GitHub go into folder/repos/; with `live`, new public DNS reads go into
    folder/reads/dns/. investigations.py gives each investigation one of these.

    A simulated workspace (`sim_name`) reads only what its connectors bring into its folder: repositories the simulated
    GitHub gives it, and account reads in its reads/accounts/. Nothing under fixtures/ is on its disk, and no public
    DNS read is made: it holds the ones it was given.
    """
    folder = Path(folder).resolve()
    if sim_name:
        return World(repos=(str(folder / "repos" / "*"),), accounts=(folder / "reads" / "accounts",), dns=folder / "reads" / "dns",
                     folder=folder, live_dns=False, sim=sim_name)
    return World(repos=(str(ROOT / "fixtures" / "*" / "*"), str(folder / "repos" / "*")),
                 accounts=(CONSTRUCTED, folder / "reads" / "accounts"), dns=folder / "reads" / "dns", folder=folder, live_dns=live)


def world_of(lead: dict) -> World:
    """The World a run was started in, from its first move: its own folder's when it records one, else the default."""
    return run_world(ROOT / lead["folder"], live=bool(lead.get("live")), sim_name=lead.get("sim")) if lead.get("folder") else DEFAULT_WORLD


def connectors_of(world: World) -> list[dict]:
    """The connectors attached to a simulated workspace (investigations.attach), as its folder records them. None elsewhere."""
    if world.sim is None or world.folder is None:
        return []
    try:
        return json.loads((world.folder / "connectors.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _github_source(world: World, token: str | None) -> tuple[str, str | None, str]:
    """Where GitHub is asked, with which token, and what it is called: the real one with the given token, or a scenario's fake with its own."""
    if world.sim:
        api, own = sim.github(world.sim)
        return api, own, "the simulated GitHub"
    return github.API, token, "GitHub"


# A hostname a live public DNS read may be made of: letters, digits and hyphens, a dot at least, not an address, and
# not under a name kept for examples, tests or local networks (RFC 2606, 6761, 6762, 7686, 8375, and .internal).
HOSTNAME = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?")
NOT_PUBLIC = {"example", "test", "invalid", "localhost", "local", "internal", "onion", "arpa"}


def public_name(host: str) -> bool:
    host = host.lower().rstrip(".")
    return bool(HOSTNAME.fullmatch(host)) and host.rsplit(".", 1)[-1] not in NOT_PUBLIC


_RANGES: list = []


def live_read(host: str, today: str | None = None) -> dict:
    """A new public DNS read of one hostname (resolve.read). The providers' published lists are read once and kept six hours."""
    try:
        if not _RANGES or time.monotonic() - _RANGES[0] > 6 * 3600:
            _RANGES[:] = [time.monotonic(), resolve.Ranges().load()]
        return resolve.read(host, _RANGES[1], today=today)
    except (OSError, ValueError, KeyError) as err:  # URLError and timeouts are OSErrors
        raise Refused(f"the public DNS read of {host} failed ({getattr(err, 'reason', None) or err}); nothing was saved") from None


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
    for m in moves:
        if m.get("github") and not (ROOT / m["path"]).is_dir():
            raise Refused(f"{m['path']} is not on disk: the run downloaded github.com/{m['github']['repo']} at commit {m['github']['commit']} "
                          "there, and a rebuild reads only what was downloaded (nothing is fetched)")
    conn = open_fresh(Path(store))
    try:
        load_seed(conn, seed)
        scanned = load_repos(conn, seed, [ROOT / m["path"] for m in moves if m.get("path")], say=quiet)
        for m in moves:
            if m.get("github"):  # a downloaded archive has no .git folder: where it came from is in the journal
                conn.execute("MATCH (r:Repo {name: $name}) SET r.url = $url, r.commit = $commit, r.downloaded = $when",
                             {"name": Path(m["path"]).name, "url": None if m["github"].get("simulated") else github.url(m["github"]["repo"]),
                              "commit": (m["github"]["commit"] or "")[:12] or None, "when": m["github"]["downloaded"]})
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
             "read": m.get("read"), "note": m.get("note"), "folder": m.get("folder"), "live": m.get("live"), "sim": m.get("sim"),
             "listed": [x["name"] for x in m["listed"]] if m.get("listed") else None,
             "listed_pushed": [x["pushed"] for x in m["listed"]] if m.get("listed") else None,
             "listed_kb": [x["size_kb"] for x in m["listed"]] if m.get("listed") else None,
             "github": m["github"]["repo"] if m.get("github") else None,
             "commit": m["github"]["commit"] if m.get("github") else None,
             "chosen_by": (m.get("chosen_by") or {}).get("model") or (m.get("chosen_by") or {}).get("by"),
             "chosen_reason": (m.get("chosen_by") or {}).get("reason"),
             "chosen_tokens": (m.get("chosen_by") or {}).get("tokens")} for m in moves]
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
        if m.get("move") == "read-account" and m.get("zones"):  # a whole Cloudflare account, read live: its zones too
            found["Zone"][1].extend({"id": m["id"], "key": z, "evidence": why} for z in m["zones"])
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

def frontier(store: Path, include_closed: bool = False, world: World | None = None) -> list[dict]:
    """What could be followed next, read from the graph, ranked. `world` defaults to the one the run was started in."""
    conn = relate.connect(str(store), read_only=True)
    try:
        return _frontier(conn, shown(store), include_closed, world)
    finally:
        conn.close()


def _frontier(conn, store: str, include_closed: bool, world: World | None = None) -> list[dict]:
    q = lambda cypher, **params: [dict(r) for r in conn.execute(cypher, params)]
    lead = next(iter(q("MATCH (m:Move {id: 'm0'}) RETURN m.lead_kind AS kind, m.lead_value AS value, m.on AS on, m.listed AS listed, "
                       "m.listed_pushed AS listed_pushed, m.listed_kb AS listed_kb, m.folder AS folder, m.live AS live, m.sim AS sim")), None)
    if lead is None:
        raise Refused(f"{store} was not grown from a lead; start one with: uv run python -m lead start")
    world = world or world_of(lead)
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

    # 0. a simulated workspace's connectors: each is a starting point until it has been read
    accounts = {a["key"] for a in q("MATCH (c:Account) RETURN c.key AS key")}
    lists = [dict(m) for m in q("MATCH (m:Move {kind: 'list-repos'}) RETURN m.id AS id, m.target AS owner, m.listed AS listed, "
                                 "m.listed_pushed AS pushed, m.listed_kb AS kb, m.on AS on ORDER BY m.n")]
    for c in connectors_of(world):
        if c["provider"] == "github" and c["who"] not in {x["owner"] for x in lists}:
            add("owner", c["who"], "list-repos", f"the GitHub connector is attached ({c['how']}): {c['said']}; listing asks GitHub which public "
                f"repositories {c['who']} has, the most recently pushed first (forks and archived ones left out, at most {github.LISTED})",
                [c["evidence"]], "m0")
        elif c["provider"] == "cloudflare" and f"cloudflare:{c['org']}" not in accounts:
            add("account", f"cloudflare:{c['org']}", "read-account", f"the Cloudflare connector is attached ({c['how']}): {c['said']}; reading "
                "the account asks its API for every zone the token can see, each zone's DNS records, and its Pages projects, and saves "
                "what it keeps in this workspace's reads/accounts/", [c["evidence"]], "m0", snapshot=None, live="cloudflare")
        elif c["provider"] == "aws" and f"aws:{c['org']}" not in accounts:
            add("account", f"aws:{c['org']}", "read-account", f"the AWS connector is attached ({c['how']}): {c['said']}; reading the account "
                "asks Resource Explorer what it holds and in which regions, and Bedrock which inference profiles it has and where each "
                "may serve a request, and saves what it keeps in this workspace's reads/accounts/", [c["evidence"]], "m0", snapshot=None, live="aws")
        elif c["how"] == "saved" and f"{c['cloud']}:{c['org']}" not in accounts:
            add("account", f"{c['cloud']}:{c['org']}", "read-account", f"the {c['title']} connector is attached: {c['said']}",
                [c["evidence"]], "m0", snapshot=c["file"])

    # 1. repositories: the one the lead names, those a GitHub listing holds, and those an account read shows something built from
    if lead["kind"] == "repo" and lead["value"] not in repos:
        path = disk.get(lead["value"])
        add("repo", lead["value"], "scan-repo" if path else None,
            f"the lead names it; on disk at {shown(path)}" + (" (a constructed example)" if constructed(path) else "") if path
            else "the lead names it; no repository of that name is on disk, and nothing is cloned", [], "m0", path=shown(path) if path else None)
    if lead["kind"] == "github":
        owner, one = github.parse(lead["value"])
        lists.insert(0, {"id": "m0", "owner": owner, "one": one, "listed": [] if one else list(lead["listed"] or []),
                         "pushed": lead["listed_pushed"], "kb": lead["listed_kb"], "on": lead["on"]})
    gh = "the simulated GitHub" if world.sim else "GitHub"
    listed: dict[str, str] = {}  # a repository's name -> the owner whose listing holds it
    for got in lists:
        owner, one, names = got["owner"], got.get("one"), list(got["listed"] or [])
        listed.update({name: owner for name in names})
        for n, (name, pushed, kb) in enumerate([(one, None, 0)] if one else zip(names, got["pushed"] or [""] * len(names), got["kb"] or [0] * len(names))):
            if name in repos:
                continue
            full = f"{owner}/{name}"
            why = ("the lead names it: a public repository on GitHub" if one else
                   f"{gh} lists it among {owner}'s public repositories (listed {got['on']}; forks and archived ones left out, "
                   f"at most the {github.LISTED} most recently pushed); last pushed {pushed}")
            if kb > github.MAX_REPO_KB:
                why += f"; GitHub counts it at {kb / 1024:.0f} MB, over the {github.MAX_REPO_KB // 1024} MB this reads, so it is not downloaded"
            elif world.folder:
                why += f"; following it downloads it from {gh} into this run's folder (its files are read as data; nothing in it is installed, built or run)"
            else:
                why += "; nothing is downloaded in this World"
            add("repo", full, "scan-repo" if world.folder and kb <= github.MAX_REPO_KB else None, why,
                [f"{gh}: {full} (simulated: no such repository exists)" if world.sim else github.url(full)], got["id"],
                github=full, path=None, order=n)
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
        if a["app"] in listed and a["app"] not in repos:
            why += f"; {gh}'s listing of {listed[a['app']]} holds a repository named {a['app']} (repo:{listed[a['app']]}/{a['app']}), not downloaded yet"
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

    # 5. hostnames the graph holds: written in a scanned file, or a name in a zone read. The default World lists only those a
    #    saved public DNS read covers; a World that reads DNS live lists every public one, and the lead's own hostname
    folded_dns = {r["name"] for r in q("MATCH (n:Resolution) RETURN n.name AS name")}
    dns_reads = {s["host"]: s for s in resolve.saved(world.dns)}
    written: dict[str, list[dict]] = {}
    for f in q("MATCH (f:File)-[u:USES]->(s:Service {kind: 'hosted'}) WHERE u.via STARTS WITH 'host ' AND NOT f.test AND NOT f.probe "
               "RETURN substring(u.via, 5) AS host, f.key AS key, f.repo AS repo, u.evidence AS evidence ORDER BY host, repo, evidence"):
        written.setdefault(f["host"], []).append(f)
    named = {h["host"]: h["zone"] for h in q("MATCH (z:Zone)-[:HAS_HOST]->(h:Host) WHERE NOT h.name STARTS WITH '_' RETURN h.name AS host, z.name AS zone")}
    asked = {lead["value"]: "the lead names it"} if lead["kind"] == "host" and world.live_dns else {}
    held = set(written) | set(named) | set(asked)
    todo = ({h for h in held if public_name(h)} | (held & set(dns_reads))) - folded_dns if world.live_dns else held & set(dns_reads) - folded_dns
    for host in sorted(todo):
        snap, files = dns_reads.get(host), written.get(host, [])
        callers = sorted({f["repo"] for f in files})
        because = (f"{', '.join(callers)} write{'s' if len(callers) == 1 else ''} {host} ({len(files)} file{'s' if len(files) != 1 else ''})" if files
                   else f"{host} is a name in the zone {named[host]}" if host in named else asked[host])
        origin = min((found_by[("Repo", r)] for r in callers if ("Repo", r) in found_by), key=lambda i: int(i[1:]), default=None) \
            or found_by.get(("Zone", named.get(host))) or ("m0" if host in asked else None)
        if snap:
            add("host", host, "resolve-host", f"{because}; a saved public DNS read of it is held ({snap['by']}, read {snap['read']})",
                [f"{f['repo']} {f['evidence']}" for f in files] + [shown(world.dns / snap["file"])], origin,
                len(behind({f["key"] for f in files})), snapshot=snap["file"])
        else:
            add("host", host, "resolve-host", f"{because}; no public DNS read of it is held, so following it makes one now "
                f"({resolve.RESOLVERS['google'][3]}) and saves it into {shown(world.dns)}",
                [f"{f['repo']} {f['evidence']}" for f in files], origin, len(behind({f["key"] for f in files})), snapshot=None)

    # 6. open questions, by how much rests on each
    for qn in _questions(conn, behind, include_closed):
        if not qn["rests"] and not include_closed:
            continue  # a question about a provider nothing found so far reaches: listed with --all
        looked = f"; searched {qn['looks']} time{'s' if qn['looks'] != 1 else ''} already" if qn["looks"] else ""
        closed = "" if qn["status"] == "open" else f" ({qn['status']})"
        add("question", qn["id"], "memory", f"{qn['text']}{closed} ({qn['rests']} file{'s' if qn['rests'] != 1 else ''} rest on it{looked})",
            [], None, qn["rests"], searched=bool(qn["looks"]), question_kind=qn["kind"], status=qn["status"],
            command=f"uv run python -m memory --store {store} show {qn['id']}")

    entries.sort(key=lambda e: (e["searched"], not e["follow"] and e["kind"] != "question", ORDER[e["kind"]], -e["rests"], e.get("order", 0), e["id"]))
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
          world: World = DEFAULT_WORLD, token: str | None = None) -> dict:
    """Empty the store, load provider knowledge only, and record the lead as move m0.

    A github lead (an owner, or owner/repo) needs a World with a folder of its own, and asks GitHub now: for a
    repository, that it is public and not too large; for an owner, its public repositories, which the journal
    records so that neither the frontier nor a replay asks again. `token` is a GitHub token: it is sent with those
    requests and never written anywhere. A run with a folder records the folder in m0, so its World can be found again.
    """
    check_targets(store, journal)
    if kind not in ("repo", "host", "github", "workspace"):
        raise Refused("a lead is a repo (a directory name on disk), a host (a domain), github (a public GitHub owner, or owner/repo), "
                      "or a workspace (a simulated scenario, whose connectors are its starting points)")
    if kind == "workspace" and (world.sim != value or world.folder is None):
        raise Refused(f"a workspace starts from a simulated scenario ({', '.join(sim.names())}), in a folder of its own")
    if kind == "repo" and value not in on_disk(world):
        raise Refused(f"no repository named {value!r} is on disk under {world.described().replace(', ', ' or ')}; nothing is cloned")
    if kind == "host" and world.live_dns and not public_name(value):
        raise Refused(f"{value!r} is not a public hostname, and a live public DNS read is made only of one")
    if kind == "github" and world.folder is None:
        raise Refused("a GitHub lead needs a folder of its own to download into (uv run python -m lead start github <owner or owner/repo> --folder <dir>)")
    if journal.exists() and not force:
        raise Refused(f"{shown(journal)} already holds a run; choose another --journal, or pass --force to start it over")
    entry = {"op": "lead", "id": "m0", "kind": kind, "value": value.lower() if kind == "host" else value, "on": today or date.today().isoformat()}
    if world.folder is not None:
        entry.update(folder=shown(world.folder), live=world.live_dns)
        if world.sim:
            entry["sim"] = world.sim
    if kind == "github":
        entry.update(_github_lead(value, token))
    journal.parent.mkdir(parents=True, exist_ok=True)
    journal.write_text("")
    memory.append(entry, journal)
    build(store, [entry], journal, world=world)
    return entry


def _github_lead(value: str, token: str | None) -> dict:
    """What a github lead records: the repository's own name, or the owner's public repositories as GitHub lists them now."""
    try:
        owner, repo = github.parse(value)
        if repo:
            return {"value": github.repository(f"{owner}/{repo}", token)["repo"]}
        got = github.listing(owner, token)
    except github.Refused as why:
        raise Refused(str(why)) from None
    if not got["repos"]:
        raise Refused(f"GitHub lists no public repositories of {got['owner']} that are not forks or archived")
    return {"value": got["owner"], "listed": got["repos"], "listing": {k: got[k] for k in ("seen", "forks", "archived")}}


def _download(full: str, world: World, token: str | None) -> tuple[str, dict, list[str]]:
    """Download a public GitHub repository into the World's folder. Returns its path, what the journal records, and what to say."""
    if world.folder is None:
        raise Refused(f"nothing is downloaded in this World, so github.com/{full} is not")
    name, into = full.split("/")[1], world.folder / "repos"
    clash = [Path(p) for pattern in world.repos for p in glob.glob(pattern)
             if Path(p).name == name and Path(p).is_dir() and not Path(p).resolve().is_relative_to(into.resolve())]
    if clash:
        raise Refused(f"a repository named {name} is already on disk at {shown(clash[0])}; two repositories of one name cannot be "
                      f"told apart, so github.com/{full} is not downloaded")
    into.mkdir(parents=True, exist_ok=True)
    api, token, gh = _github_source(world, token)
    try:
        got = github.download(full, into / name, token, api)
    except github.Refused as why:
        raise Refused(str(why)) from None
    if world.sim:
        got["simulated"] = world.sim
    path = shown(into / name)
    said = [f"downloaded {'github.com/' + got['repo'] if not world.sim else got['repo'] + ' from ' + gh} at commit {(got['commit'] or 'unknown')[:12]} into {path}: {got['files']} files, "
            f"{got['bytes'] / 1e6:.1f} MB unpacked; nothing in it was installed, built or run"]
    if got["left_out"]:
        said.append("left out: " + ", ".join(f"{kind} ({n})" for kind, n in got["left_out"].items()))
    if got["stopped"]:
        said.append(f"{got['stopped']}: the rest was not unpacked, so the scan covers only part of the repository")
    if not token:
        said.append(f"note: {github.NO_TOKEN}")
    return path, got, said


def _list_repos(owner: str, world: World, token: str | None) -> tuple[dict, list[str]]:
    """List an owner's public repositories, as a GitHub connector does. Returns what the journal records, and what to say."""
    api, token, gh = _github_source(world, token)
    try:
        got = github.listing(owner, token, api)
    except github.Refused as why:
        raise Refused(str(why)) from None
    if not got["repos"]:
        raise Refused(f"{gh} lists no public repositories of {got['owner']} that are not forks or archived")
    left = [f"{got[k]} {k}" for k in ("forks", "archived") if got[k]]
    return ({"listed": got["repos"], "listing": {k: got[k] for k in ("seen", "forks", "archived")}},
            [f"{gh} lists {got['seen']} public repositories of {got['owner']}" + (f" ({', '.join(left)} left out)" if left else "") +
             f": {', '.join(r['name'] for r in got['repos'])}; nothing is downloaded until one is followed"])


def _read_aws(target: str, store: Path, world: World, today: str | None) -> tuple[dict, list[str]]:
    """Read an AWS account through its APIs, as its connector does, and save what is kept in the workspace's reads/accounts/.

    Bedrock is asked in the region Resource Explorer searches from and in every region where the graph shows code
    calling Bedrock. Only a simulated workspace reads AWS live: its fake, signed with the scenario's own keys.
    """
    if not world.sim or world.folder is None:
        raise Refused(f"account:{target}: only a simulated workspace reads an AWS account live here")
    api, creds = sim.aws(world.sim)
    a, label = sim.scenario(world.sim)["aws"], sim.scenario(world.sim)["label"]
    conn = relate.connect(str(store), read_only=True)
    try:
        called = sorted({r["code"] for r in conn.execute("MATCH (x:Asset)-[:OF]->(:Service {name: 'Amazon Bedrock'}), (x)-[:IN]->(g:Region) "
                                                          "WHERE g.cloud = 'aws' RETURN DISTINCT g.code AS code")})
    finally:
        conn.close()
    asked = sorted({a["explorer"], *called})
    try:
        snap = aws_reader.collect(creds, a["explorer"], asked, api, by=f"AWS APIs (STS, Resource Explorer, Bedrock), at the simulated AWS ({label})",
                                  today=today)
    except aws_reader.Refused as why:
        raise Refused(f"the AWS read failed: {why}; nothing was saved") from None
    org = target.split(":", 1)[1]
    if snap["org"] != org:
        raise Refused(f"the keys are for the AWS account {snap['org']}, not {org}; nothing was saved")
    snap.update(constructed=True, simulated=world.sim, about=f"Read through account/aws.py from the simulated AWS: {label}. {a.get('source', '')}".strip())
    path = world.folder / "reads" / "accounts" / f"aws-{org}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snap, indent=1) + "\n", encoding="utf-8")
    said = [f"read the AWS account {org} through its APIs (the simulated AWS), signed in as the {snap['identity']['kind'].replace('-', ' ')} "
            f"{snap['identity']['name']}: Resource Explorer, searched in {a['explorer']}, lists {len(snap['resources'])} regional "
            f"resource{'s' if len(snap['resources']) != 1 else ''} and {snap['global_resources']} global; Bedrock, asked in "
            f"{', '.join(asked)}, lists {len(snap['profiles'])} inference profile{'s' if len(snap['profiles']) != 1 else ''}; saved to {shown(path)}"]
    said += [f"{r['type']} {r['name']} in {r['region']}" for r in snap["resources"]]
    said += [f"inference profile {p['name']} ({', '.join(p['model'])}), asked in {p['region']}: may serve a request in {', '.join(p['destinations'])}"
             for p in snap["profiles"]]
    return {**snap, "file": path.name, "path": shown(path)}, said


def _read_cloudflare(target: str, world: World, today: str | None) -> tuple[dict, list[str]]:
    """Read a whole Cloudflare account through its API, as its connector does, and save what is kept in the workspace's reads/accounts/.

    Only a simulated workspace reads Cloudflare live: its fake, with the scenario's own token. A replay folds in the saved file.
    """
    if not world.sim or world.folder is None:
        raise Refused(f"account:{target}: only a simulated workspace reads a Cloudflare account live here")
    api, token = sim.cloudflare(world.sim)
    label = sim.scenario(world.sim)["label"]
    try:
        snaps = cloudflare_reader.collect(None, token, api, by=f"Cloudflare API v4, at the simulated Cloudflare ({label})")
    except SystemExit as why:
        raise Refused(f"the Cloudflare read failed: {why}; nothing was saved") from None
    org = target.split(":", 1)[1]
    snap = next((s for s in snaps if s["org"] == org), None)
    if snap is None:
        raise Refused(f"the token sees no Cloudflare account {org} ({', '.join(s['org'] for s in snaps) or 'none'}); nothing was saved")
    snap.update(read=today or snap["read"], constructed=True, simulated=world.sim,
                about=f"Read through account/cloudflare.py from the simulated Cloudflare: {label}.")
    path = world.folder / "reads" / "accounts" / f"cloudflare-{org}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snap, indent=1) + "\n", encoding="utf-8")
    records = sum(len(z["records"]) for z in snap["zones"])
    return ({**snap, "file": path.name, "path": shown(path)},
            [f"read the Cloudflare account {org} through its API (the simulated Cloudflare): {len(snap['zones'])} "
             f"zone{'s' if len(snap['zones']) != 1 else ''} ({', '.join(z['name'] for z in snap['zones'])}), {records} DNS records, "
             f"{len(snap['pages'])} Pages project{'s' if len(snap['pages']) != 1 else ''}; saved to {shown(path)}",
             "kept: names, record types, whether Cloudflare proxies a name, where a name points, SPF includes and CAA issuers; "
             "addresses and the text of other TXT records were dropped"])


def follow(frontier_id: str, store: Path, today: str | None = None, world: World | None = None, token: str | None = None,
           chosen_by: dict | None = None) -> dict:
    """Make one move. Returns the journal entry, with `before` and `after` counts and the frontier it left.

    `world` defaults to the one the run was started in. `token` is a GitHub token for a download: it is sent to
    api.github.com and never written anywhere. `chosen_by` says who chose the move, kept in the journal and on the
    Move node: {"by": "person", "how": ...}, or {"by": "agent", "model": ..., "reason": ..., "tokens": ...}.
    """
    check_targets(store)
    journal = journal_of(store)
    check_targets(store, journal)
    entries = read_journal(journal)
    world = world or world_of(entries[0] if entries else {})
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
    # one past the highest: a journal whose connector was disconnected has gaps (investigations.detach)
    move = {"op": "move", "id": f"m{1 + max(int(m['id'][1:]) for m in moves_of(entries))}", "move": entry["move"], "target": frontier_id.split(":", 1)[1],
            "frontier": frontier_id, "from": entry["from"], "why": entry["why"], "evidence": entry["evidence"],
            "on": today or date.today().isoformat(), **({"chosen_by": chosen_by} if chosen_by else {}),
            **({} if today else {"at": datetime.now(timezone.utc).isoformat(timespec="seconds")})}
    said: list[str] = []
    if entry["move"] == "list-repos":
        got, more = _list_repos(move["target"], world, token)
        move.update(got)
        said += more
    elif entry["move"] == "read-account" and entry.get("live") == "cloudflare":
        read, more = _read_cloudflare(move["target"], world, today)
        move.update(snapshot=read["file"], read=read["read"], account=f"cloudflare:{read['org']}", new_read=True,
                    zones=[z["name"] for z in read["zones"]])
        said += more
    elif entry["move"] == "read-account" and entry.get("live") == "aws":
        read, more = _read_aws(move["target"], store, world, today)
        move.update(snapshot=read["file"], read=read["read"], account=f"aws:{read['org']}", new_read=True)
        said += more
    elif entry["move"] == "scan-repo" and entry.get("github"):
        move["path"], move["github"], more = _download(entry["github"], world, token)
        if move["github"]["stopped"]:
            move["note"] = f"{move['github']['stopped']}; the rest of the repository was not unpacked"
        said += more
    elif entry["move"] == "scan-repo":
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
    elif entry["move"] == "resolve-host" and entry["snapshot"] is None:
        if not world.live_dns or not public_name(move["target"]):
            raise Refused(f"{frontier_id}: no public DNS read of it is held, and this World makes no new one")
        snap = live_read(move["target"], today)
        path = resolve.save(snap, Path(world.dns))
        move.update(snapshot=path.name, read=snap["read"], new_read=True)
        said.append(f"made a public DNS read of {move['target']}: {snap['by']}, read {snap['read']}; saved to {shown(path)}")
        said.append(f"it shows: {resolve.summary(snap, Seed.load(DEFAULT_SEED))}")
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


def replay(journal: Path, store: Path, world: World | None = None) -> dict:
    """Rebuild a store from a journal. The journal is read and not written: the memory appends to a copy.

    `world` defaults to the one the run was started in. Nothing is downloaded or read from the network: a
    repository the run downloaded, and a DNS read it made, are read from where the run saved them.
    """
    check_targets(store)
    if not Path(journal).is_file():
        raise Refused(f"no journal at {shown(journal)}")
    entries = read_journal(journal)
    if not entries or entries[0].get("op") != "lead":
        raise Refused(f"{shown(journal)} does not begin with a lead; it is not a run's journal")
    world = world or world_of(entries[0])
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
