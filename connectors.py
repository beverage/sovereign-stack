"""Connectors and coverage: where an account has been read, and where nobody has looked.

The code names providers. An account read shows what is really there, but only for the providers a
connector exists for, and only for the organisations, zones or projects that were named. For every
other provider the code is the only evidence, and the graph used to say nothing about that: a provider
nobody had looked at was simply absent from the account layer. This module makes the absence a fact
that can be asked for.

The one piece of new data is connectors.toml, a file in git: which providers have a connector, its state
(built, planned, or decided against), and what a read shows. `sync` folds it into the store, and every
scan calls it, so a store rebuilt from a clone has the same catalogue:

    (:Connector {key, name, state, shows, scope, module, stated_text, stated_by, stated_on, evidence})
        -[:READS {evidence: "connectors.toml:<line>"}]->(:Service)

A hosted service with no READS edge into it has no connector.

Coverage itself is not written into the store: it is derived each time it is asked for. It depends on
three things that change separately (what the code names, which accounts were read, which workspace
holds which account), `python -m account` deletes and rewrites every Account node, and a stored
"not read" would go on saying so after a read was made. Derived, it is one pattern, here for a
workspace's files; the same with (repo)-[:DEPLOYS_TO]->(s) in place of the second line for what it
deploys to:

    MATCH (w:Workspace {key: $workspace})-[:INCLUDES]->(repo:Repo)
    MATCH (repo)-[:HAS]->(:Feature)<-[:PART_OF]-(f:File)-[:USES]->(s:Service {kind: 'hosted'})
    WHERE NOT f.test AND NOT f.probe
      AND NOT EXISTS { (w)-[:INCLUDES]->(:Account)-[:WITH]->(s) }
      AND NOT EXISTS { (w)-[:INCLUDES]->(:Zone)<-[:HOLDS]-(:Account)-[:WITH]->(s) }
    OPTIONAL MATCH (k:Connector)-[:READS]->(s)
    RETURN s.name AS service, coalesce(k.state, 'none') AS connector, k.shows AS a_read_shows,
           count(DISTINCT f) AS files, collect(DISTINCT repo.name) AS repos
    ORDER BY files DESC

What the words mean. Coverage is asked per workspace and per hosted service, for every service a
repository of the workspace reaches: a file of it uses the service, a deploy config of it names the
service, or an account or a statement shows the service in front of it or under it. Test files and
benchmark, probe and spike scripts are set aside, as everywhere else. A provider behind a provider
(Supabase on AWS) is not listed: no account of the user's would show it.

An account counts for a workspace when the workspace holds it, or holds one of its DNS zones (then only
those zones count), or when the account shows something tied to one of the workspace's repositories
although no workspace holds it. An account another workspace holds is that workspace's read: it is
named beside the service, and it does not make the service read here.

  read              An account for the service counts for this workspace, and every deployment the
                    workspace's code declares on the service was found in it. "Found" is matched on
                    declared deployments only: a file that calls the provider is counted as resting on
                    it, and no read is matched against a single file. A read lists what was named and
                    nothing else, so "read" never means the whole account was seen: the connector's
                    scope is printed beside it. The store does not know how many organisations, zones
                    or projects exist that were not named.
  read in part      An account counts, and a deployment the code declares was not in what was read.
                    It may run in an organisation that was not read, or not at all; where the owner has
                    said which, the statement is shown as a statement.
  not read          The code names the service and no account for it counts for this workspace. Split
                    by the connector: built (a read can be made today), planned, or none; a connector
                    decided against is listed under none, with the words of whoever decided.
                    Not read means nobody has looked. It does not mean nothing is there.
  seen only by an   No file and no deploy config of the workspace names the service, and an account or
  account or a      a statement shows it in front of a repository or under it. The opposite gap: the
  statement         code is silent and something else speaks.

The unread services of a workspace are ordered by how much rests on each: a service that is called, or
deployed on, comes before one that files are only fetched from; then by the number of files resting on
it (the files that use it, and the files behind those through imports); then by repositories, then by
declared deployments, then by name. That ordered list is "suggested by your code". A constructed
example has no accounts by design, so everything in it is unread: it is listed, labelled, and given no
rank. Repositories in no workspace are listed the same way, because no account can be held for them.

    uv run python -m connectors --store <store>     # fold connectors.toml into a store again
"""
from __future__ import annotations

import argparse
import tomllib
from pathlib import Path

import workspaces

ROOT = Path(__file__).resolve().parent
CATALOGUE = ROOT / "connectors.toml"
STATES = {"built": "built", "planned": "planned", "declined": "decided against"}
# the headings, in the order they are shown
HEADINGS = [
    ("read", "Read"),
    ("read_in_part", "Read in part"),
    ("not_read_built", "Not read, a connector is built"),
    ("not_read_planned", "Not read, a connector is planned"),
    ("not_read_none", "Not read, no connector"),
    ("seen_only", "Seen only by an account or a statement"),
]
UNREAD = ("not_read_built", "not_read_planned", "not_read_none")
ORDER = ("a service that is called, or deployed on, before one that files are only fetched from; then by the files resting on it "
         "(the files that use it and the files behind those through imports), then by repositories, declared deployments, name")

# The pattern in the docstring, as it is run: the services a workspace's files use for which it holds no account.
NOT_READ = """
MATCH (w:Workspace {key: $workspace})-[:INCLUDES]->(repo:Repo)
MATCH (repo)-[:HAS]->(:Feature)<-[:PART_OF]-(f:File)-[:USES]->(s:Service {kind: 'hosted'})
WHERE NOT f.test AND NOT f.probe
  AND NOT EXISTS { (w)-[:INCLUDES]->(:Account)-[:WITH]->(s) }
  AND NOT EXISTS { (w)-[:INCLUDES]->(:Zone)<-[:HOLDS]-(:Account)-[:WITH]->(s) }
OPTIONAL MATCH (k:Connector)-[:READS]->(s)
RETURN s.name AS service, coalesce(k.state, 'none') AS connector, k.shows AS a_read_shows,
       count(DISTINCT f) AS files, collect(DISTINCT repo.name) AS repos
ORDER BY files DESC
"""

_USES = """
MATCH (repo:Repo)-[:HAS]->(:Feature)<-[:PART_OF]-(f:File)-[u:USES]->(s:Service {kind: 'hosted'})
RETURN repo.name AS repo, s.name AS service, f.path AS path, (f.test OR f.probe) AS aside, coalesce(u.mode, 'call') = 'call' AS calls
"""
# files that reach a file that uses the service, through imports; the files that use it are taken out afterwards
_BEHIND = """
MATCH (f:File)-[:USES]->(s:Service {kind: 'hosted'}) WHERE NOT f.test AND NOT f.probe
WITH DISTINCT f, s
MATCH p = ANY SHORTEST (g:File)-[:IMPORTS]->+(f) WHERE NOT g.test AND NOT g.probe
RETURN DISTINCT s.name AS service, g.repo AS repo, g.path AS path
"""
_DECLARED = """
MATCH (a:Asset {kind: 'deploy'})-[:OF]->(s:Service)
OPTIONAL MATCH (a)-[:OBSERVED_AS]->(d:Deployment)<-[:RUNS]-(c:Account)
RETURN a.repo AS repo, a.name AS app, s.name AS service, a.stated AS stated, a.stated_text AS stated_text, a.stated_by AS stated_by,
       a.stated_on AS stated_on, collect(DISTINCT c.key) AS found_in, collect(DISTINCT d.name) AS found_as, collect(DISTINCT d.status) AS status
ORDER BY repo, app
"""
_SEEN = """
MATCH (repo:Repo)-[x:FRONTED_BY|RUNS_ON]->(s:Service)
OPTIONAL MATCH (h:Host {name: x.host})<-[:HAS_HOST]-(z:Zone)
RETURN repo.name AS repo, type(x) AS edge, s.name AS service, coalesce(x.basis, 'account read') AS basis, x.host AS host, x.hosts AS hosts,
       x.app AS app, x.status AS status, x.read AS read, x.stated_text AS stated_text, x.stated_by AS stated_by, x.stated_on AS stated_on,
       z.name AS zone, EXISTS { (repo)-[:DEPLOYS_TO]->(s) } AS declared
ORDER BY repo, edge, host
"""
_ACCOUNTS = """
MATCH (c:Account)-[:WITH]->(s:Service)
OPTIONAL MATCH (c)-[:RUNS]->(d:Deployment)
OPTIONAL MATCH (a:Asset)-[:OBSERVED_AS]->(d)
OPTIONAL MATCH (d)-[:BUILT_FROM]->(b:Repo)
WITH c, s, collect(DISTINCT d.name) AS apps, collect(DISTINCT a.repo) + collect(DISTINCT b.name) AS shows,
     collect(DISTINCT CASE WHEN a IS NULL AND b IS NULL THEN d.name END) AS undeclared
OPTIONAL MATCH (c)-[:HOLDS]->(z:Zone)
RETURN c.key AS key, c.org AS org, c.read AS read, c.by AS by, c.constructed AS constructed, s.name AS service, apps, shows, undeclared, collect(DISTINCT z.name) AS zones
ORDER BY service, org
"""
_CONNECTORS = """
MATCH (k:Connector) OPTIONAL MATCH (k)-[:READS]->(s:Service)
RETURN k.key AS key, k.name AS name, k.state AS state, k.shows AS shows, k.scope AS scope, k.module AS module, k.stated_text AS stated_text,
       k.stated_by AS stated_by, k.stated_on AS stated_on, k.evidence AS evidence, k.missing AS missing, k.position AS position,
       collect(s.name) AS reads
ORDER BY position
"""


def _line(text: str, key: str) -> int | None:
    return next((n for n, line in enumerate(text.splitlines(), 1) if line.strip() == f"[{key}]"), None)


def sync(conn, catalogue: Path = CATALOGUE) -> dict:
    """Fold connectors.toml into the store. Safe to run again: it clears what it wrote and writes it anew."""
    conn.execute("CREATE CONSTRAINT connector_key IF NOT EXISTS FOR (n:Connector) REQUIRE n.key IS UNIQUE")
    conn.execute("MATCH (k:Connector) DETACH DELETE k")
    text = catalogue.read_text(encoding="utf-8") if catalogue.is_file() else ""
    known = {r["name"] for r in conn.execute("MATCH (s:Service) RETURN s.name AS name")}
    rows, edges, problems, taken = [], [], [], {}
    for position, (key, table) in enumerate(tomllib.loads(text).items()):
        if not isinstance(table, dict) or table.get("state") not in STATES:
            problems.append(f"{key}: needs a state, one of {', '.join(STATES)}")
            continue
        if table["state"] == "declined" and not (table.get("stated") and table.get("by") and table.get("on")):
            problems.append(f"{key}: a connector decided against needs the words (stated), who said them (by) and when (on)")
            continue
        number = _line(text, key)
        evidence = f"{catalogue.name}:{number}" if number else catalogue.name
        reads = list(table.get("reads", []))
        rows.append({"key": key, "name": table.get("name") or key, "state": table["state"], "shows": table.get("shows"),
                     "scope": table.get("scope"), "module": table.get("module"), "stated_text": table.get("stated"),
                     "stated_by": table.get("by"), "stated_on": table.get("on"), "position": position, "evidence": evidence,
                     "missing": [s for s in reads if s not in known]})
        for service in reads:
            if service in taken:
                problems.append(f"{key}: {service} is already read by {taken[service]}; left with that one")
            elif service in known:
                taken[service] = key
                edges.append({"key": key, "service": service, "evidence": evidence})
    if rows:
        conn.execute("UNWIND $rows AS r MERGE (k:Connector {key: r.key}) SET k += r, k.source = $source", {"rows": rows, "source": catalogue.name})
    if edges:
        conn.execute("UNWIND $rows AS r MATCH (k:Connector {key: r.key}), (s:Service {name: r.service}) "
                     "MERGE (k)-[x:READS]->(s) SET x.evidence = r.evidence, x.source = $source", {"rows": edges, "source": catalogue.name})
    hosted = conn.execute("MATCH (s:Service {kind: 'hosted'}) RETURN count(s) AS n, "
                          "count(CASE WHEN EXISTS { (:Connector)-[:READS]->(s) } THEN 1 END) AS tied").fetchone()
    return {"connectors": catalogue_of(conn), "problems": problems, "hosted": hosted["n"], "tied": hosted["tied"]}


def catalogue_of(conn) -> list[dict]:
    """The connectors in a store, in file order, each with the services it reads."""
    return [{**dict(r), "reads": sorted(r["reads"]), "missing": list(r["missing"] or [])} for r in conn.execute(_CONNECTORS)]


def summary(done: dict) -> str:
    """What a sync did, for the scan to print."""
    if not done["connectors"]:
        return f"connectors: none ({CATALOGUE.name} names none)"
    by_state = ", ".join(f"{n} {STATES[state]}" for state in STATES if (n := sum(k["state"] == state for k in done["connectors"])))
    lines = [f"connectors: {len(done['connectors'])} from {CATALOGUE.name} ({by_state}); of {done['hosted']} hosted services, "
             f"{done['tied']} have one named and {done['hosted'] - done['tied']} have none"]
    for k in done["connectors"]:
        if k["missing"]:
            lines.append(f"  {k['key']}: named in the file, not a service in the store: {', '.join(k['missing'])}")
    lines += [f"  not used, {p}" for p in done["problems"]]
    return "\n".join(lines)


def coverage(store) -> dict:
    """Coverage per workspace, as plain data, read from the store alone. The same content `queries.py --only coverage` prints.

    `store` is an open connection or the path of a store (opened read-only and closed again). Returns:

      catalogue   True when the store holds connectors. When False, every unread service says "no connector"
                  only because nothing was folded in: treat `connector` as not known.
      connectors  the catalogue in file order: key, name, state, shows, scope, module, the statement behind a
                  connector decided against, evidence (connectors.toml:<line>), reads, missing
      order       how the unread services are ordered, in words
      headings    [(status, heading)] in the order they are shown
      workspaces  the workspaces in file order, then "in no workspace" when a repository is in none. Each:
                  key (None for no workspace), name, label, constructed, ranked (False for a constructed example
                  and for no workspace), repos, and services: one entry per hosted service it reaches, with
                    service, status (one of the headings' keys), rank (1 is the most rested on; None when read,
                    seen only, or the workspace is not ranked), connector (the catalogue entry, or None),
                    rests     {calling, fetching, behind, files, repos, deployments, set_aside}: files that call it,
                              files that only fetch from it, files behind those through imports, the three as one
                              count of distinct files, the repositories, the declared deployments, and the
                              test and probe files that name it and are counted nowhere
                    declared  deployments the code declares on it: repo, app, found, found_as, status, and the
                              owner's statement when there is one (stated, stated_text, stated_by, stated_on)
                    seen      what an account or a statement shows that is not from the code: repo, edge
                              (FRONTED_BY or RUNS_ON), basis, host, app, read, declared (the code declares it too)
                    accounts  the accounts that count for this workspace: org, read, by, held (False when no
                              workspace holds it), zones (when it counts by its zones), apps, undeclared
                    elsewhere accounts for the same service that another workspace holds: org, read, workspace
    """
    if isinstance(store, (str, Path)):
        import relate
        conn = relate.connect(str(store), read_only=True)
        try:
            return coverage(conn)
        finally:
            conn.close()
    conn = store
    seen = workspaces.overview(conn)
    catalogue = catalogue_of(conn)
    connector = {service: k for k in catalogue for service in k["reads"]}
    groups = [dict(w, ranked=not w["constructed"], held=[a["key"] for a in w["accounts"]]) for w in seen["workspaces"]]
    loose = seen["unassigned"]
    if loose["repos"]:
        groups.append({"key": None, "name": "In no workspace", "label": "In no workspace", "constructed": False, "ranked": False,
                       "repos": loose["repos"], "held": [a["key"] for a in loose["accounts"]], "zones": [z["name"] for z in loose["zones"]]})
    shown = {w["key"]: w["label"] for w in seen["workspaces"]}

    uses = [dict(r) for r in conn.execute(_USES)]
    behind: dict[str, set] = {}
    for r in conn.execute(_BEHIND):
        behind.setdefault(r["service"], set()).add((r["repo"], r["path"]))
    declared = [dict(r) for r in conn.execute(_DECLARED)]
    shows = [dict(r) for r in conn.execute(_SEEN)]
    accounts = [dict(r) for r in conn.execute(_ACCOUNTS)]

    for g in groups:
        repos, services = set(g["repos"]), []
        names = ({u["service"] for u in uses if u["repo"] in repos} | {d["service"] for d in declared if d["repo"] in repos}
                 | {x["service"] for x in shows if x["repo"] in repos})
        for name in sorted(names):
            mine = [u for u in uses if u["service"] == name and u["repo"] in repos]
            counted = {(u["repo"], u["path"]) for u in mine if not u["aside"]}
            calling = {(u["repo"], u["path"]) for u in mine if not u["aside"] and u["calls"]}
            aside = {(u["repo"], u["path"]) for u in mine if u["aside"]}
            further = {f for f in behind.get(name, ()) if f[0] in repos} - counted
            deploys = [{**d, "found": bool(d["found_in"])} for d in declared if d["service"] == name and d["repo"] in repos]
            seen_here = [x for x in shows if x["service"] == name and x["repo"] in repos]
            if not counted and not deploys and not seen_here:
                continue  # named by test or probe files only, and nothing else speaks of it
            counts, elsewhere = [], []
            for a in (a for a in accounts if a["service"] == name):
                zones = sorted(set(a["zones"]) & set(g["zones"]))
                home = seen["of"]["Account"].get(a["key"])
                # held by nobody, and it shows a repository of this workspace: by an app, or by a zone no workspace holds
                nobodys = {z for z in a["zones"] if z not in seen["of"]["Zone"]}
                tied = (set(a["shows"]) & repos) | {x["repo"] for x in seen_here if x["zone"] in nobodys}
                if a["key"] in g["held"] or zones or (tied and home is None):
                    whole = a["key"] in g["held"] or not zones
                    counts.append({"org": a["org"], "read": a["read"], "by": a["by"], "constructed": a.get("constructed"), "held": a["key"] in g["held"] or bool(zones),
                                   "zones": [] if a["key"] in g["held"] else zones, "apps": a["apps"] if whole else [],
                                   "undeclared": a["undeclared"] if whole else []})
                else:
                    elsewhere.append({"org": a["org"], "read": a["read"], "workspace": shown.get(home),
                                      "zones": sorted(set(a["zones"]) - set(g["zones"]))})
            k = connector.get(name)
            if not counted and not deploys:
                status = "seen_only"
            elif counts:
                status = "read" if all(d["found"] for d in deploys) else "read_in_part"
            else:
                status = {"built": "not_read_built", "planned": "not_read_planned"}.get((k or {}).get("state"), "not_read_none")
            services.append({
                "service": name, "status": status, "rank": None, "connector": k,
                "rests": {"calling": len(calling), "fetching": len(counted - calling), "behind": len(further),
                          "files": len(counted | further), "repos": sorted({f[0] for f in counted} | {d["repo"] for d in deploys}),
                          "deployments": [f"{d['app']} ({d['repo']})" for d in deploys], "set_aside": len(aside)},
                "declared": deploys, "seen": seen_here, "accounts": counts, "elsewhere": elsewhere})
        unread = sorted((s for s in services if s["status"] in UNREAD),
                        key=lambda s: (not (s["rests"]["calling"] or s["rests"]["deployments"]), -s["rests"]["files"],
                                       -len(s["rests"]["repos"]), -len(s["rests"]["deployments"]), s["service"]))
        for position, s in enumerate(unread, 1):
            s["rank"] = position if g["ranked"] else None
        position = {s["service"]: n for n, s in enumerate(unread)}
        g["services"] = sorted(services, key=lambda s: (position.get(s["service"], -1), s["service"]))
    keep = ("key", "name", "label", "constructed", "ranked", "repos", "services")
    return {"catalogue": bool(catalogue), "connectors": catalogue, "order": ORDER, "headings": HEADINGS,
            "workspaces": [{k: g[k] for k in keep} for g in groups]}


def main() -> None:
    import relate
    ap = argparse.ArgumentParser(prog="connectors", description=__doc__.splitlines()[0])
    ap.add_argument("--store", type=Path, required=True, help="the store to fold connectors.toml into (one writer at a time)")
    args = ap.parse_args()
    conn = relate.connect(str(args.store))
    print(summary(sync(conn)))
    conn.close()


if __name__ == "__main__":
    main()
