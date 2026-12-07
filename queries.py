"""Queries over the store. Opens it read-only, so it can run beside anything else.

    uv run python queries.py                    # query 1, then query 2 for Amazon
    uv run python queries.py --org "Anthropic"  # query 2 for another organisation

Preliminary: queries 1 and 2 of the five planned. Fallbacks are not modelled yet, so query 2
lists what is *reachable* from an organisation and flags a documented local alternative
instead of subtracting it.
"""
from __future__ import annotations

import argparse

import relate

# The lens is a choice, stated on screen, never implied. This default is one reading of "exposed".
LENS = "operator incorporated outside the EU"
EU = ["AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT", "LV", "LT", "LU",
      "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE"]

HOPS = "[:ROUTES_TO|SERVES|HOSTED_ON]"
# Code in a feature that reaches a hosted service. Test files are left out.
REACH = """
MATCH (repo:Repo)-[:HAS]->(feat:Feature)<-[:PART_OF]-(f:File)-[u:USES]->(s:Service {kind: 'hosted'})
WHERE NOT f.test
"""

EXPOSURE = REACH + f"""
MATCH (s)-{HOPS}->{{0,3}}(t:Service)-[b:OPERATED_BY]->(o:Org)
WHERE NOT o.incorporated_in IN $inside
RETURN o.name AS org, o.incorporated_in AS incorporated_in, o.source AS source, o.as_of AS as_of,
       o.entity AS entity, o.located_in AS located_in, o.location_kind AS location_kind,
       o.eu_entity AS eu_entity, o.eu_entity_located_in AS eu_in, o.eu_location_kind AS eu_kind,
       o.eu_contract_law AS eu_law,
       collect(DISTINCT b.role) AS roles, count(DISTINCT feat) AS features, count(DISTINCT f) AS files,
       collect(DISTINCT repo.name) AS repos, collect(DISTINCT s.name) AS called
ORDER BY features DESC, org
"""

OWNED_FROM_OUTSIDE = REACH + f"""
MATCH (s)-{HOPS}->{{0,3}}(t:Service)-[:OPERATED_BY]->(o:Org)-[q:ACQUIRED_BY]->(owner:Org)
WHERE o.incorporated_in IN $inside AND NOT owner.incorporated_in IN $inside
RETURN o.name AS org, o.incorporated_in AS incorporated_in, owner.name AS owner,
       owner.incorporated_in AS owner_incorporated_in, q.date AS since, q.source AS source,
       count(DISTINCT feat) AS features, collect(DISTINCT repo.name) AS repos, collect(DISTINCT s.name) AS called
ORDER BY org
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


def sourced(row) -> str:
    return f"source {row['source']}, read {row['as_of']}" if row["source"] else "no source recorded yet"


def eu_entity(row) -> str | None:
    """A fact on its own axis: the entity an EU customer contracts with, when the source names a different one."""
    if not row["eu_entity"]:
        return None
    return f"EU customers contract with {row['eu_entity']} ({row['eu_in']}: {row['eu_kind']}; {row['eu_law']} law)"


def exposure(conn) -> None:
    print(f"\n=== 1. Exposure under the lens: {LENS} ===")
    print("    (a lens the reader chooses, not a verdict; through hidden hops; test files left out)\n")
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
    print("\n  Incorporation not stated by the source (a finding in itself; not counted above):")
    for r in [r for r in rows if r["incorporated_in"] == "unknown"]:
        where = f"address given: {r['located_in']}, {r['location_kind']}" if r["located_in"] else "no address given"
        print(f"  {r['org']}: {r['features']} features in {', '.join(sorted(r['repos']))}; {where}")
        print(f"      {sourced(r)}")
        if eu_entity(r):
            print(f"      {eu_entity(r)}")
    print("\n  Incorporated inside the EU, owned from outside it:")
    for r in conn.execute(OWNED_FROM_OUTSIDE, {"inside": EU}):
        print(f"  {r['org']} ({r['incorporated_in']}) acquired by {r['owner']} ({r['owner_incorporated_in']}) on {r['since']}: "
              f"{r['features']} features in {', '.join(sorted(r['repos']))} via {', '.join(sorted(r['called']))}; source {r['source']}")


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
