"""Measure a store an agent grew from one lead against the committed store, which is the answer key.

    uv run python compare.py runs/praxanto.live --workspace reference-stack
    uv run python compare.py runs/afterflow.live --workspace hackathons --repo par-hack-game
    uv run python compare.py grown.live --repo praxanto-web --repo praxanto-gateway --journal runs/x.jsonl

The scope (which repositories, and which account reads go with them) is always taken from the key. For
each kind of thing the key holds in that scope, this prints how many of them the agent's store holds,
which are missing by name, and what the agent's store holds in the same scope that the key does not.
Things are matched by the keys the graph itself uses (a repository's name, a service's name, an
account's key, a hostname), never by position or count. Both stores are opened read-only; a store that
cannot be opened because a writer holds it is copied and the copy is read.

It prints numbers. What they mean is the reader's call.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

import relate

ROOT = Path(__file__).resolve().parent
HOPS = "ROUTES_TO|SERVES|HOSTED_ON"


# ---------------------------------------------------------------------------------------------------
# Opening a store without ever writing to it

def open_read_only(path: Path, force_copy: bool = False):
    """A read-only connection to the store, or to a copy of it when the store itself cannot be opened."""
    if not path.exists():
        raise SystemExit(f"{path}: no such store")
    if not force_copy:
        try:
            conn = relate.connect(str(path), read_only=True)
            list(conn.execute("MATCH (n) RETURN count(n) AS n"))
            return conn, None
        except Exception as exc:  # a writer holds it, or it is mid-commit
            reason = f"{type(exc).__name__}: {exc}"
    else:
        reason = "asked for with --copy"
    tmp = Path(tempfile.mkdtemp(prefix="compare-"))
    copy = tmp / path.name
    if path.is_dir():
        shutil.copytree(path, copy)
    else:
        shutil.copy2(path, copy)
    return relate.connect(str(copy), read_only=True), f"read from a copy of {path} ({reason})"


def rows(conn, cypher: str, **params) -> list[dict]:
    try:
        return [dict(r) for r in conn.execute(cypher, params)]
    except Exception as exc:
        # A store grown from one lead may not have a label or a relationship type yet. That is an empty
        # answer, not a failure; anything else is raised.
        text = str(exc).lower()
        if any(word in text for word in ("unknown label", "unknown relationship", "not found", "does not exist", "no such")):
            return []
        raise


# ---------------------------------------------------------------------------------------------------
# The scope, always read from the key

def workspace_scope(key_conn, key: str) -> dict:
    found = rows(key_conn, "MATCH (w:Workspace {key: $key}) RETURN w.name AS name, w.constructed AS constructed", key=key)
    if not found:
        known = [r["k"] for r in rows(key_conn, "MATCH (w:Workspace) RETURN w.key AS k ORDER BY w.position")]
        raise SystemExit(f"the key has no workspace '{key}'; it has: {', '.join(known)}")
    members = rows(key_conn, "MATCH (w:Workspace {key: $key})-[:INCLUDES]->(x) "
                             "RETURN labels(x)[0] AS label, coalesce(x.key, x.name) AS k", key=key)
    return {
        "label": found[0]["name"] + (" (a constructed example)" if found[0]["constructed"] else ""),
        "repos": sorted(m["k"] for m in members if m["label"] == "Repo"),
        "accounts": sorted(m["k"] for m in members if m["label"] == "Account"),
        "zones": sorted(m["k"] for m in members if m["label"] == "Zone"),
    }


# ---------------------------------------------------------------------------------------------------
# What a store holds within a scope. Every value is a set of printable keys.

def holdings(conn, repos: list[str], accounts: list[str], zones: list[str]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}

    out["repositories"] = {r["k"] for r in rows(conn,
        "MATCH (r:Repo)-[:HAS]->(:Feature) WHERE r.name IN $repos RETURN DISTINCT r.name AS k", repos=repos)}

    reach = rows(conn,
        "MATCH (r:Repo)-[:HAS]->(:Feature)<-[:PART_OF]-(:File)-[:USES]->(s:Service {kind: 'hosted'}) "
        "WHERE r.name IN $repos RETURN DISTINCT r.name AS repo, s.name AS service", repos=repos)
    reach += rows(conn,
        f"MATCH (r:Repo)-[:DEPLOYS_TO|RUNS_ON|FRONTED_BY]->(s:Service) "
        "WHERE r.name IN $repos RETURN DISTINCT r.name AS repo, s.name AS service", repos=repos)
    out["repository reaches hosted service"] = {f"{r['repo']} -> {r['service']}" for r in reach}

    # The services behind those, through the hops between services, and the hops themselves.
    hop_edges = rows(conn, f"MATCH (a:Service)-[h:{HOPS}]->(b:Service) RETURN a.name AS a, type(h) AS t, b.name AS b")
    reached = {r["service"] for r in reach}
    hops: set[str] = set()
    frontier = set(reached)
    while frontier:
        nxt = set()
        for e in hop_edges:
            if e["a"] in frontier:
                hops.add(f"{e['a']} -[{e['t']}]-> {e['b']}")
                if e["b"] not in reached:
                    nxt.add(e["b"])
        reached |= nxt
        frontier = nxt
    out["hosted services, with those behind them"] = reached
    out["hops between services"] = hops

    operated = rows(conn, "MATCH (s:Service)-[:OPERATED_BY]->(o:Org) RETURN s.name AS s, o.name AS o")
    acquired = rows(conn, "MATCH (a:Org)-[:ACQUIRED_BY]->(b:Org) RETURN a.name AS a, b.name AS b")
    orgs = {e["o"] for e in operated if e["s"] in reached}
    grew = True
    while grew:
        more = {e["b"] for e in acquired if e["a"] in orgs} - orgs
        grew = bool(more)
        orgs |= more
    out["organisations behind them"] = orgs

    calls = rows(conn, "MATCH (f:File)-[c:CALLS]->(t:Repo) WHERE f.repo IN $repos "
                       "RETURN f.repo AS repo, f.path AS path, c.app AS app, t.name AS target", repos=repos)
    out["calls between repositories"] = {f"{c['repo']} -> {c['target']} (app {c['app']})" for c in calls}
    out["files that make those calls"] = {f"{c['repo']}:{c['path']} -> {c['target']}" for c in calls}

    assets = rows(conn, "MATCH (r:Repo)-[:HAS_ASSET]->(a:Asset) WHERE r.name IN $repos "
                        "OPTIONAL MATCH (a)-[:IN]->(g:Region) RETURN a.key AS asset, g.key AS region", repos=repos)
    out["assets"] = {a["asset"] for a in assets}
    out["assets placed in a region"] = {f"{a['asset']} in {a['region']}" for a in assets if a["region"]}

    # Account reads. An account, deployment, zone or hostname is in scope when the graph ties it to a
    # repository in scope, or when the key's workspace claims it.
    built = rows(conn, "MATCH (a:Account)-[:RUNS]->(d:Deployment)-[:BUILT_FROM]->(r:Repo) WHERE r.name IN $repos "
                       "RETURN a.key AS account, d.key AS deployment", repos=repos)
    pointed = rows(conn, "MATCH (z:Zone)-[:HAS_HOST]->(h:Host)-[:POINTS_TO]->(:Deployment)-[:BUILT_FROM]->(r:Repo) "
                         "WHERE r.name IN $repos RETURN z.name AS zone, z.account AS account, h.name AS host", repos=repos)
    pointed += rows(conn, "MATCH (z:Zone)-[:HAS_HOST]->(h:Host)-[:STATED_AS]->(r:Repo) "
                          "WHERE r.name IN $repos RETURN z.name AS zone, z.account AS account, h.name AS host", repos=repos)
    claimed_zones = rows(conn, "MATCH (z:Zone) WHERE z.name IN $zones OPTIONAL MATCH (z)-[:HAS_HOST]->(h:Host) "
                               "RETURN z.name AS zone, z.account AS account, h.name AS host", zones=zones)
    claimed_accounts = rows(conn, "MATCH (a:Account) WHERE a.key IN $accounts OPTIONAL MATCH (a)-[:RUNS]->(d:Deployment) "
                                  "RETURN a.key AS account, d.key AS deployment", accounts=accounts)
    out["account reads"] = ({r["account"] for r in built + claimed_accounts}
                            | {r["account"] for r in pointed + claimed_zones if r["account"]})
    out["deployments an account shows"] = {r["deployment"] for r in built + claimed_accounts if r["deployment"]}
    out["DNS zones"] = {r["zone"] for r in pointed + claimed_zones}
    out["hostnames"] = {r["host"] for r in pointed + claimed_zones if r["host"]}

    front = rows(conn, "MATCH (r:Repo)-[e:FRONTED_BY|RUNS_ON]->(s:Service) WHERE r.name IN $repos "
                       "RETURN r.name AS repo, type(e) AS t, s.name AS service, coalesce(e.host, e.app, '') AS at", repos=repos)
    out["what an account read puts in front of, or under, a repository"] = {
        f"{f['repo']} -[{f['t']}]-> {f['service']}" + (f" ({f['at']})" if f["at"] else "") for f in front}
    return out


def outside(conn, key_conn, repos: list[str], in_scope: dict[str, set[str]]) -> dict[str, list[str]]:
    """What the agent's store holds that is outside the scope altogether: said, never counted."""
    theirs = {r["k"] for r in rows(conn, "MATCH (r:Repo)-[:HAS]->(:Feature) RETURN DISTINCT r.name AS k")} - set(repos)
    in_key = {r["k"] for r in rows(key_conn, "MATCH (r:Repo) RETURN r.name AS k")}
    named_only = {r["k"] for r in rows(conn, "MATCH (r:Repo) WHERE NOT EXISTS { (r)-[:HAS]->(:Feature) } RETURN r.name AS k")}
    accounts = {r["k"] for r in rows(conn, "MATCH (a:Account) RETURN a.key AS k")} - in_scope["account reads"]
    zones = {r["k"] for r in rows(conn, "MATCH (z:Zone) RETURN z.name AS k")} - in_scope["DNS zones"]
    hosts = {r["k"] for r in rows(conn, "MATCH (h:Host) RETURN h.name AS k")} - in_scope["hostnames"]
    return {
        "repositories scanned, outside the scope, that the key also holds": sorted(theirs & in_key),
        "repositories scanned that the key does not hold at all": sorted(theirs - in_key),
        "repositories named and not scanned": sorted(named_only),
        "account reads outside the scope": sorted(accounts),
        "DNS zones outside the scope": sorted(zones),
        "hostnames outside the scope": sorted(hosts),
    }


def memory_counts(conn) -> dict:
    status = {r["s"]: r["n"] for r in rows(conn, "MATCH (q:Question) RETURN q.status AS s, count(*) AS n")}
    return {
        "questions": sum(status.values()),
        "open": status.get("open", 0),
        "facts": (rows(conn, "MATCH (f:Fact) RETURN count(f) AS n") or [{"n": 0}])[0]["n"],
        "searches that found nothing": (rows(conn, "MATCH (l:Look) RETURN count(l) AS n") or [{"n": 0}])[0]["n"],
    }


def journal_counts(path: Path) -> dict:
    """Lines of the run's journal, by what each line says it is. The journal is the run: one line per move."""
    kinds: dict[str, int] = {}
    moves: dict[str, int] = {}
    total = nothing = 0
    lead = None
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        total += 1
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            kinds["unreadable"] = kinds.get("unreadable", 0) + 1
            continue
        op = str(entry.get("op") or "unlabelled")
        kinds[op] = kinds.get(op, 0) + 1
        if op == "lead":
            lead = f"{entry.get('kind')} {entry.get('value')}"
        if op == "move":
            move = str(entry.get("move") or "unnamed")
            moves[move] = moves.get(move, 0) + 1
            nothing += 1 if entry.get("nothing") else 0
    return {"lines": total, "lead": lead, "moves": sum(moves.values()), "moves by kind": moves,
            "moves that found nothing": nothing, "by kind": kinds}


# ---------------------------------------------------------------------------------------------------

def main() -> None:
    ap = argparse.ArgumentParser(description="What of the answer key does an agent-built store hold?")
    ap.add_argument("store", type=Path, help="the agent-built store (a store directory or a .rl file)")
    ap.add_argument("--key", type=Path, default=ROOT / "stack.rl", help="the answer key (default: the committed stack.rl)")
    ap.add_argument("--workspace", metavar="KEY", help="scope: one workspace of the key (reference-stack, hackathons, …)")
    ap.add_argument("--repo", action="append", default=[], metavar="NAME",
                    help="scope: these repositories (repeatable). With --workspace, narrows the workspace to them")
    ap.add_argument("--journal", type=Path, help="the run's journal, to print how many moves the store took")
    ap.add_argument("--copy", action="store_true", help="read a copy of the agent's store even if it opens")
    ap.add_argument("--json", action="store_true", help="print the result as JSON")
    args = ap.parse_args()
    if not args.workspace and not args.repo:
        ap.error("give a scope: --workspace KEY, or --repo NAME (repeatable), or both")

    key_conn, key_note = open_read_only(args.key)
    agent_conn, agent_note = open_read_only(args.store, args.copy)

    if args.workspace:
        ws = workspace_scope(key_conn, args.workspace)
        label = f"workspace {args.workspace}: {ws['label']}"
        repos, accounts, zones = ws["repos"], ws["accounts"], ws["zones"]
        if args.repo:
            strangers = [r for r in args.repo if r not in repos]
            if strangers:
                raise SystemExit(f"not in the workspace {args.workspace}: {', '.join(strangers)}")
            # Narrowed to named repositories: an account or zone counts only if the graph ties it to one of them.
            repos, accounts, zones = sorted(args.repo), [], []
            label += f", narrowed to {', '.join(repos)}"
    else:
        known = {r["k"] for r in rows(key_conn, "MATCH (r:Repo) RETURN r.name AS k")}
        strangers = [r for r in args.repo if r not in known]
        if strangers:
            raise SystemExit(f"the key holds no repository named: {', '.join(strangers)}")
        repos, accounts, zones = sorted(args.repo), [], []
        label = f"repositories {', '.join(repos)}"

    key = holdings(key_conn, repos, accounts, zones)
    # The agent's store is asked exactly the same question: the same repositories, and the same accounts
    # and zones the key's workspace claims. An account the agent never reached is then missing, and one
    # its own graph ties to a repository in scope, where the key's does not, is an extra.
    agent = holdings(agent_conn, repos, accounts, zones)

    result_rows = []
    held_total = of_total = 0
    for name, wanted in key.items():
        have = agent.get(name, set())
        held, missing, extra = wanted & have, sorted(wanted - have), sorted(have - wanted)
        held_total += len(held)
        of_total += len(wanted)
        result_rows.append({"what": name, "held": len(held), "of": len(wanted), "missing": missing, "extra": extra})
    result = {
        "store": str(args.store), "key": str(args.key), "scope": label,
        "rows": result_rows, "held": held_total, "of": of_total,
        "extra": sum(len(r["extra"]) for r in result_rows),
        "outside": outside(agent_conn, key_conn, repos, agent),
        "memory": memory_counts(agent_conn),
        "notes": [n for n in (key_note, agent_note) if n],
    }
    if args.journal:
        result["journal"] = {"path": str(args.journal), **journal_counts(args.journal)}

    if args.json:
        print(json.dumps(result, indent=2))
        return

    print(f"\n=== What of the key does {args.store} hold? ===")
    print(f"    key: {args.key}    scope: {label}")
    print("    matched by the graph's own keys; tests and spike scripts are included, because this compares what")
    print("    the stores hold, not what an answer counts")
    for note in result["notes"]:
        print(f"    note: {note}")
    width = max(len(r["what"]) for r in result_rows)
    print()
    for r in result_rows:
        print(f"  {r['what']:<{width}}  {r['held']:>3} of {r['of']:<3}" + (f"   and {len(r['extra'])} the key does not have" if r["extra"] else ""))
        for m in r["missing"]:
            print(f"      missing: {m}")
        for e in r["extra"]:
            print(f"      not in the key: {e}")
    print(f"\n  {'every row together':<{width}}  {held_total:>3} of {of_total:<3}" + (f"   and {result['extra']} the key does not have" if result["extra"] else ""))

    said = False
    for what, names in result["outside"].items():
        if names:
            if not said:
                print("\n  In the agent's store and outside this scope (named, not counted):")
                said = True
            print(f"      {what}: {', '.join(names)}")
    m = result["memory"]
    print(f"\n  The agent's store also holds {m['questions']} questions ({m['open']} open), {m['facts']} checked facts "
          f"and {m['searches that found nothing']} recorded searches that found nothing.")
    if args.journal:
        j = result["journal"]
        by_move = ", ".join(f"{n} {k}" for k, n in sorted(j["moves by kind"].items()))
        others = ", ".join(f"{n} {k}" for k, n in sorted(j["by kind"].items()) if k not in ("lead", "move"))
        print(f"  Its journal, {j['path']}: the lead is {j['lead'] or 'not recorded'}; {j['moves']} moves"
              + (f" ({by_move})" if by_move else "")
              + (f", {j['moves that found nothing']} of which searched and found nothing" if j["moves that found nothing"] else "")
              + (f"; memory lines: {others}" if others else "") + ".")
        print(f"  From one lead and {j['moves']} moves, this store holds {held_total} of the {of_total} things the key holds in this scope.")
    print()


if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:
        sys.exit(0)
