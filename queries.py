"""Queries over the store. Opens it read-only, so it can run beside anything else.

    uv run python queries.py                    # query 1, then query 2 for Amazon
    uv run python queries.py --org "Anthropic"  # query 2 for another organisation

Preliminary: queries 1 and 2 of the five planned. Fallbacks are not modelled yet, so query 2
lists what is *reachable* from an organisation and flags a documented local alternative
instead of subtracting it. Query 2 then follows the dependency outwards: through imports inside
a repository, and across repositories where one calls an app another deploys.
"""
from __future__ import annotations

import argparse

import relate

# The lens is a choice, stated on screen, never implied. This default is one reading of "exposed".
# It judges the group parent: the operator itself, or whoever acquired it. The entity an EU customer
# contracts with (Amazon's Luxembourg company, Anthropic's Irish one) is shown beside it as a separate fact.
LENS = "the operator's group parent is incorporated outside the EU"
EU = ["AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT", "LV", "LT", "LU",
      "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE"]

HOPS = "[:ROUTES_TO|SERVES|HOSTED_ON]"
# Code in a feature that reaches a hosted service. Test files are left out, and so are benchmark,
# probe and spike scripts (File.probe): both are recognised by path, and their links stay in the graph.
REACH = """
MATCH (repo:Repo)-[:HAS]->(feat:Feature)<-[:PART_OF]-(f:File)-[u:USES]->(s:Service {kind: 'hosted'})
WHERE NOT f.test AND NOT f.probe
"""

EXPOSURE = REACH + f"""
MATCH (s)-{HOPS}->{{0,3}}(t:Service)-[b:OPERATED_BY]->(op:Org)-[:ACQUIRED_BY]->{{0,3}}(o:Org)
WHERE NOT EXISTS {{ (o)-[:ACQUIRED_BY]->(:Org) }} AND NOT o.incorporated_in IN $inside
RETURN o.name AS org, o.incorporated_in AS incorporated_in, o.source AS source, o.as_of AS as_of,
       o.entity AS entity, o.located_in AS located_in, o.location_kind AS location_kind,
       o.eu_entity AS eu_entity, o.eu_entity_located_in AS eu_in, o.eu_location_kind AS eu_kind,
       o.eu_contract_law AS eu_law,
       collect(DISTINCT CASE WHEN op <> o THEN op.name + ' (' + op.incorporated_in + ')' END) AS through,
       collect(DISTINCT b.role) AS roles, count(DISTINCT feat) AS features, count(DISTINCT f) AS files,
       collect(DISTINCT repo.name) AS repos, collect(DISTINCT s.name) AS called
ORDER BY features DESC, org
"""

WHAT_IF = REACH + f"""
MATCH p = (s)-{HOPS}->{{0,3}}(t:Service)-[b:OPERATED_BY]->(o:Org)
WHERE o.name = $org OR EXISTS {{ (o)-[:ACQUIRED_BY]->{{1,3}}(:Org {{name: $org}}) }}
RETURN repo.name AS repo, feat.name AS feature, [n IN nodes(p) | n.name] AS chain, b.role AS role,
       count(DISTINCT f) AS files, collect(DISTINCT u.confidence) AS confidence,
       min(u.evidence + '  (' + u.via + ')  because  ' + u.basis) AS example,
       count(DISTINCT CASE WHEN u.alt_local IS NOT NULL THEN f END) AS files_with_local_alternative
ORDER BY repo, feature, size(chain), chain
"""

WHAT_IF_DEPLOYS = f"""
MATCH (repo:Repo)-[d:DEPLOYS_TO]->(s:Service)
MATCH p = (s)-{HOPS}->{{0,3}}(t:Service)-[:OPERATED_BY]->(o:Org)
WHERE o.name = $org OR EXISTS {{ (o)-[:ACQUIRED_BY]->{{1,3}}(:Org {{name: $org}}) }}
RETURN repo.name AS repo, [n IN nodes(p) | n.name] AS chain, d.evidence AS evidence, d.detail AS detail
ORDER BY repo
"""


# The files that reach $org directly, however many hops the provider chain has.
DIRECT = f"""
MATCH (f:File)-[:USES]->(s:Service {{kind: 'hosted'}}) WHERE NOT f.test AND NOT f.probe
MATCH (s)-{HOPS}->{{0,3}}(:Service)-[:OPERATED_BY]->(o:Org)
WHERE o.name = $org OR EXISTS {{ (o)-[:ACQUIRED_BY]->{{1,3}}(:Org {{name: $org}}) }}
WITH collect(DISTINCT f) AS direct
"""

# Files that reach one of those through imports, by how many imports away the nearest one is.
BEHIND = DIRECT + """
MATCH p = ANY SHORTEST (g:File)-[:IMPORTS]->+(f:File)
WHERE f IN direct AND NOT g.test AND NOT g.probe AND NOT g IN direct
WITH g, min(length(p)) AS hops
RETURN g.repo AS repo, hops, count(*) AS files ORDER BY repo, hops
"""

# Other repositories whose code calls an app deployed by a repository that reaches $org.
ACROSS = DIRECT + """
UNWIND direct AS f WITH DISTINCT f.repo AS callee
MATCH (c:File)-[call:CALLS]->(:Repo {name: callee}) WHERE NOT c.test AND NOT c.probe
OPTIONAL MATCH p = ANY SHORTEST (g:File)-[:IMPORTS]->+(c) WHERE NOT g.test AND NOT g.probe
RETURN c.repo AS caller, callee, count(DISTINCT c) AS files, count(DISTINCT g) AS behind,
       max(length(p)) AS deepest, collect(DISTINCT call.app) AS apps, collect(DISTINCT call.confidence) AS confidence,
       min(call.evidence + '  (' + call.via + ')  because  ' + call.basis) AS example
ORDER BY caller
"""

# One chain end to end, the longest: a file, the imports that lead to the calling file, the app it
# calls, a file in that app's repository that reaches the provider, and the provider chain.
LONGEST = f"""
MATCH (c:File)-[call:CALLS]->(r:Repo) WHERE NOT c.test AND NOT c.probe
MATCH (f:File {{repo: r.name}})-[u:USES]->(s:Service {{kind: 'hosted'}}) WHERE NOT f.test AND NOT f.probe
MATCH q = (s)-{HOPS}->{{0,3}}(:Service)-[:OPERATED_BY]->(o:Org)
WHERE o.name = $org OR EXISTS {{ (o)-[:ACQUIRED_BY]->{{1,3}}(:Org {{name: $org}}) }}
MATCH p = ANY SHORTEST (g:File)-[:IMPORTS]->+(c) WHERE NOT g.test AND NOT g.probe
RETURN g.repo AS caller, [n IN nodes(p) | n.path] AS imports, call.evidence AS call_evidence, call.app AS app,
       r.name AS callee, f.path AS file, u.evidence AS use_evidence, u.via AS via, [n IN nodes(q) | n.name] AS chain
ORDER BY length(p) DESC, size(chain) DESC, COUNT {{ (:File)-[:IMPORTS]->(f) }} DESC, caller, file LIMIT 1
"""

# Benchmark, probe and spike scripts that reach $org, directly or by calling an app whose code does.
# They are not counted anywhere above; this only says that they exist.
ASIDE = f"""
MATCH (f:File {{probe: true}})-[u:USES]->(s:Service {{kind: 'hosted'}})
MATCH (s)-{HOPS}->{{0,3}}(:Service)-[:OPERATED_BY]->(o:Org)
WHERE o.name = $org OR EXISTS {{ (o)-[:ACQUIRED_BY]->{{1,3}}(:Org {{name: $org}}) }}
RETURN f.repo AS repo, count(DISTINCT f) AS files, min(u.evidence) AS example, null AS callee ORDER BY repo
"""

ASIDE_CALLS = DIRECT + """
UNWIND direct AS f WITH DISTINCT f.repo AS callee
MATCH (c:File {probe: true})-[call:CALLS]->(:Repo {name: callee})
RETURN c.repo AS repo, count(DISTINCT c) AS files, min(call.evidence) AS example, callee ORDER BY repo
"""


def sourced(row) -> str:
    return f"source {row['source']}, read {row['as_of']}" if row["source"] else "no source recorded yet"


def eu_entity(row) -> str | None:
    """A fact on its own axis: the entity an EU customer contracts with, when the source names a different one."""
    if not row["eu_entity"]:
        return None
    return f"EU customers contract with {row['eu_entity']} ({row['eu_in']}: {row['eu_kind']}; {row['eu_law']} law)"


def exposure(conn) -> None:
    print(f"\n=== 1. Exposure under the lens: {LENS} ===")
    print("    (a lens the reader chooses, not a verdict; through hidden hops; tests, benchmarks and spikes left out)\n")
    rows = list(conn.execute(EXPOSURE, {"inside": EU}))
    known = [r for r in rows if r["incorporated_in"] != "unknown"]
    for r in known:
        role = "" if r["roles"] == ["operator"] else f" [{', '.join(r['roles'])}]"
        entity = f"{r['entity']}, " if r["entity"] and r["entity"] != r["org"] else ""
        print(f"  {r['org']} ({entity}{r['incorporated_in']}){role}: {r['features']} features, {r['files']} files in {', '.join(sorted(r['repos']))}")
        print(f"      reached by calling: {', '.join(sorted(r['called']))}")
        print(f"      {sourced(r)}")
        if eu_entity(r):
            print(f"      {eu_entity(r)}")
        if r["through"]:
            print(f"      includes services run by a company it acquired: {', '.join(sorted(r['through']))}")
    print("\n  Incorporation not stated by the source (a finding in itself; not counted above):")
    for r in [r for r in rows if r["incorporated_in"] == "unknown"]:
        where = f"address given: {r['located_in']}, {r['location_kind']}" if r["located_in"] else "no address given"
        print(f"  {r['org']}: {r['features']} features in {', '.join(sorted(r['repos']))}; {where}")
        print(f"      {sourced(r)}")
        if eu_entity(r):
            print(f"      {eu_entity(r)}")


def what_if(conn, org: str) -> None:
    print(f"\n=== 2. What if {org} went dark: features that reach it, and the chain that explains why ===")
    print("    (fallbacks are not subtracted yet; a documented local alternative is flagged)\n")
    rows = list(conn.execute(WHAT_IF, {"org": org}))
    for r in rows:
        chain = " -> ".join(r["chain"])
        role = "" if r["role"] == "operator" else f" [{r['role']}]"
        local = f"; {r['files_with_local_alternative']} of them have a local alternative documented" if r["files_with_local_alternative"] else ""
        print(f"  {r['repo']} / {r['feature']}: {chain}{role}")
        print(f"      {r['files']} files ({', '.join(sorted(r['confidence']))} confidence){local}")
        print(f"      e.g. {r['example']}")
    if not rows:
        print("  nothing in the scanned code reaches it")
    for r in conn.execute(WHAT_IF_DEPLOYS, {"org": org}):
        detail = f" ({r['detail']})" if r["detail"] else ""
        print(f"  {r['repo']} is deployed on: {' -> '.join(r['chain'])}{detail}; evidence {r['evidence']}")
    aside = list(conn.execute(ASIDE, {"org": org})) + (list(conn.execute(ASIDE_CALLS, {"org": org})) if rows else [])
    if aside:
        print("\n  Set aside, not counted here (benchmark, probe and spike scripts, recognised by their path):")
        for r in aside:
            one = r["files"] == 1
            how = f"call{'s' if one else ''} {r['callee']}" if r["callee"] else f"reach{'es' if one else ''} it"
            print(f"      {r['repo']}: {r['files']} script{'' if one else 's'} {how}, e.g. {r['example']}")
    if not rows:
        return

    behind: dict[str, list[tuple[int, int]]] = {}
    for r in conn.execute(BEHIND, {"org": org}):
        behind.setdefault(r["repo"], []).append((r["hops"], r["files"]))
    if behind:
        print("\n  Behind those files, following imports (a file that imports one of them, and so on):")
        for repo, steps in sorted(behind.items()):
            total = sum(n for _, n in steps)
            spread = ", ".join(f"{n} at {h}" for h, n in steps)
            print(f"      {repo}: {total} more files, by imports away: {spread}")

    across = list(conn.execute(ACROSS, {"org": org}))
    if across:
        print("\n  Across repositories (a file names the address of an app that another repository deploys;")
        print("  the call reaches whatever that repository's code reaches, which request needs what is not modelled):")
        for r in across:
            more = f"; {r['behind']} more files import them, up to {r['deepest']} imports away" if r["behind"] else ""
            print(f"      {r['caller']} -> {r['callee']} ({', '.join(sorted(r['apps']))}): {r['files']} files ({', '.join(sorted(r['confidence']))} confidence){more}")
            print(f"          e.g. {r['example']}")
        for r in conn.execute(LONGEST, {"org": org}):
            print("\n  The longest chain, end to end:")
            for step in r["imports"][:-1]:
                print(f"      {r['caller']}/{step}  imports")
            print(f"      {r['caller']}/{r['imports'][-1]}  calls the app {r['app']}  ({r['call_evidence']})")
            print(f"      {r['callee']}/{r['file']}  reaches {r['chain'][0]}  ({r['use_evidence']}, {r['via']})")
            print(f"      {' -> '.join(r['chain'])}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--store", default="stack.rl")
    ap.add_argument("--org", action="append", help="organisation for query 2 (repeatable; default Amazon)")
    args = ap.parse_args()
    conn = relate.connect(args.store, read_only=True)
    exposure(conn)
    for org in args.org or ["Amazon"]:
        what_if(conn, org)
    conn.close()


if __name__ == "__main__":
    main()
