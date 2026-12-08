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
from datetime import date

import relate

# The lens is a choice, stated on screen, never implied. This default is one reading of "exposed".
# It judges the group parent: the operator itself, or whoever acquired it. The entity an EU customer
# contracts with (Amazon's Luxembourg company, Anthropic's Irish one) is shown beside it as a separate fact.
LENS = "the operator's group parent is incorporated outside the EU"
EU = ["AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT", "LV", "LT", "LU",
      "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE"]

HOPS = "[:ROUTES_TO|SERVES|HOSTED_ON]"
# Ownership is a dated fact: an acquisition counts only from its date, so the same question can be asked
# of last year. An acquisition with no date on record counts always.
DATED = "coalesce({q}.date, '') <= $as_of"
# A use is marked by what its evidence shows: 'download' when it is the address of a file to fetch (model
# weights, a dataset), 'call' otherwise. Both reach the provider; only a call needs it on every request.
# A store built before the mark existed has none, and every use in it reads as a call.
CALLS_IT = "coalesce(u.mode, 'call') = 'call'"
# Code in a feature that reaches a hosted service. Test files are left out, and so are benchmark,
# probe and spike scripts (File.probe): both are recognised by path, and their links stay in the graph.
REACH = """
MATCH (repo:Repo)-[:HAS]->(feat:Feature)<-[:PART_OF]-(f:File)-[u:USES]->(s:Service {kind: 'hosted'})
WHERE NOT f.test AND NOT f.probe
"""

EXPOSURE = REACH + f"""
MATCH (s)-{HOPS}->{{0,3}}(t:Service)-[b:OPERATED_BY]->(op:Org)-[up:ACQUIRED_BY WHERE {DATED.format(q='up')}]->{{0,3}}(o:Org)
WHERE NOT EXISTS {{ (o)-[later:ACQUIRED_BY]->(:Org) WHERE {DATED.format(q='later')} }} AND NOT o.incorporated_in IN $inside
RETURN o.name AS org, o.incorporated_in AS incorporated_in, o.source AS source, o.as_of AS as_of,
       o.entity AS entity, o.located_in AS located_in, o.location_kind AS location_kind,
       o.eu_entity AS eu_entity, o.eu_entity_located_in AS eu_in, o.eu_location_kind AS eu_kind,
       o.eu_contract_law AS eu_law,
       collect(DISTINCT CASE WHEN op <> o THEN op.name + ' (' + op.incorporated_in + ')' END) AS through,
       collect(DISTINCT b.role) AS roles, count(DISTINCT feat) AS features, count(DISTINCT f) AS files,
       count(DISTINCT CASE WHEN {CALLS_IT} THEN f END) AS calling,
       collect(DISTINCT repo.name) AS repos, collect(DISTINCT s.name) AS called
ORDER BY features DESC, org
"""

# Where repositories are deployed, under the same lens. A deploy config is not a file that calls anything,
# so the reach above misses it: a project can call only European providers and still run on a host
# whose group parent is elsewhere.
EXPOSURE_DEPLOYS = f"""
MATCH (repo:Repo)-[d:DEPLOYS_TO]->(s:Service {{kind: 'hosted'}})
MATCH (s)-{HOPS}->{{0,3}}(t:Service)-[:OPERATED_BY]->(op:Org)-[up:ACQUIRED_BY WHERE {DATED.format(q='up')}]->{{0,3}}(o:Org)
WHERE NOT EXISTS {{ (o)-[later:ACQUIRED_BY]->(:Org) WHERE {DATED.format(q='later')} }} AND NOT o.incorporated_in IN $inside
RETURN o.name AS org, o.incorporated_in AS incorporated_in, o.source AS source, o.as_of AS as_of, o.entity AS entity,
       o.located_in AS located_in, o.location_kind AS location_kind,
       o.eu_entity AS eu_entity, o.eu_entity_located_in AS eu_in, o.eu_location_kind AS eu_kind, o.eu_contract_law AS eu_law,
       repo.name AS repo, count(d) AS configs, min(d.evidence) AS evidence, collect(DISTINCT d.detail) AS details
ORDER BY org, repo
"""

WHAT_IF = REACH + f"""
MATCH p = (s)-{HOPS}->{{0,3}}(t:Service)-[b:OPERATED_BY]->(o:Org)
WHERE (o.name = $org OR EXISTS {{ (o)-[own:ACQUIRED_BY WHERE {DATED.format(q='own')}]->{{1,3}}(:Org {{name: $org}}) }})
  AND ($repo IS NULL OR repo.name = $repo)
RETURN repo.name AS repo, feat.name AS feature, [n IN nodes(p) | n.name] AS chain, b.role AS role,
       count(DISTINCT f) AS files, collect(DISTINCT u.confidence) AS confidence,
       min(u.evidence + '  (' + u.via + ')  because  ' + u.basis) AS example,
       count(DISTINCT CASE WHEN u.alt_local IS NOT NULL THEN f END) AS files_with_local_alternative,
       count(DISTINCT CASE WHEN {CALLS_IT} THEN f END) AS calling
ORDER BY repo, feature, size(chain), chain
"""

WHAT_IF_DEPLOYS = f"""
MATCH (repo:Repo)-[d:DEPLOYS_TO]->(s:Service)
MATCH p = (s)-{HOPS}->{{0,3}}(t:Service)-[:OPERATED_BY]->(o:Org)
WHERE (o.name = $org OR EXISTS {{ (o)-[own:ACQUIRED_BY WHERE {DATED.format(q='own')}]->{{1,3}}(:Org {{name: $org}}) }})
  AND ($repo IS NULL OR repo.name = $repo)
RETURN repo.name AS repo, [n IN nodes(p) | n.name] AS chain, d.evidence AS evidence, d.detail AS detail
ORDER BY repo
"""


# The same reach, counted once per file: a file on two chains is in two rows above but is one file.
WHAT_IF_FILES = WHAT_IF[:WHAT_IF.index("RETURN")] + "RETURN repo.name AS repo, count(DISTINCT f) AS files ORDER BY repo"

# Assets a repository itself places in a region of a cloud that $org operates, where the provider's own
# chain does not lead there. The region says where the dependency runs, so it is one more hop to $org.
WHAT_IF_REGIONS = f"""
MATCH (repo:Repo)-[:HAS_ASSET]->(a:Asset)-[i:IN]->(g:Region), (a)-[:OF]->(s:Service)
MATCH (c:Service)-[:OPERATED_BY]->(o:Org)
WHERE c.cloud = g.cloud AND ($repo IS NULL OR repo.name = $repo)
  AND (o.name = $org OR EXISTS {{ (o)-[own:ACQUIRED_BY WHERE {DATED.format(q='own')}]->{{1,3}}(:Org {{name: $org}}) }})
  AND NOT EXISTS {{ (s)-{HOPS}->{{0,3}}(:Service)-[:OPERATED_BY]->(o) }}
OPTIONAL MATCH (g)-[:AT]->(p:Place)
RETURN DISTINCT repo.name AS repo, s.name AS service, g.code AS code, p.name AS place, i.evidence AS evidence,
       i.text AS text, i.confidence AS confidence,
       COUNT {{ (f:File {{repo: repo.name}})-[:USES]->(s) WHERE NOT f.test AND NOT f.probe }} AS files
ORDER BY repo, service
"""

# Open questions that sit on the answer: about $org, about a service whose chain reaches it, or about
# where such a service runs for a repository.
OPEN_NEAR = f"""
MATCH (q:Question {{status: 'open'}})-[:ABOUT]->(t)
WHERE ($repo IS NULL OR q.repo IS NULL OR q.repo = $repo)
  AND ( (t:Org AND t.name = $org)
     OR (t:Service AND EXISTS {{ (t)-{HOPS}->{{0,3}}(:Service)-[:OPERATED_BY]->(:Org {{name: $org}}) }}
                   AND ($repo IS NULL OR EXISTS {{ (:File {{repo: $repo}})-[:USES]->(t) }}))
     OR (t:Asset AND EXISTS {{ (t)-[:OF]->(:Service)-{HOPS}->{{0,3}}(:Service)-[:OPERATED_BY]->(:Org {{name: $org}}) }}) )
RETURN q.id AS id, q.text AS text, q.looks AS looks ORDER BY toInteger(substring(q.id, 1))
"""
UNKNOWN_SETTINGS = """
MATCH (q:Question {status: 'open', kind: 'operator'}) WHERE $repo IS NULL OR q.repo = $repo
RETURN count(q) AS n, collect(q.id)[0..8] AS ids
"""

# The files that reach $org directly, however many hops the provider chain has.
DIRECT = f"""
MATCH (f:File)-[:USES]->(s:Service {{kind: 'hosted'}}) WHERE NOT f.test AND NOT f.probe
MATCH (s)-{HOPS}->{{0,3}}(:Service)-[:OPERATED_BY]->(o:Org)
WHERE (o.name = $org OR EXISTS {{ (o)-[own:ACQUIRED_BY WHERE {DATED.format(q='own')}]->{{1,3}}(:Org {{name: $org}}) }})
  AND ($repo IS NULL OR f.repo = $repo)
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
WHERE (o.name = $org OR EXISTS {{ (o)-[own:ACQUIRED_BY WHERE {DATED.format(q='own')}]->{{1,3}}(:Org {{name: $org}}) }})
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
WHERE (o.name = $org OR EXISTS {{ (o)-[own:ACQUIRED_BY WHERE {DATED.format(q='own')}]->{{1,3}}(:Org {{name: $org}}) }})
  AND ($repo IS NULL OR f.repo = $repo)
RETURN f.repo AS repo, count(DISTINCT f) AS files, min(u.evidence) AS example, null AS callee ORDER BY repo
"""

ASIDE_CALLS = DIRECT + """
UNWIND direct AS f WITH DISTINCT f.repo AS callee
MATCH (c:File {probe: true})-[call:CALLS]->(:Repo {name: callee})
RETURN c.repo AS repo, count(DISTINCT c) AS files, min(call.evidence) AS example, callee ORDER BY repo
"""


def fetch_only(row) -> str | None:
    """What to say when some of the files only fetch files from the provider and never call it."""
    n = row["files"] - row["calling"]
    if not n:
        return None
    when = "when the fetch happens (install, build, or in a browser) is not modelled"
    if not row["calling"]:
        return f"none of them calls it: files are only fetched from it (models, data); {when}"
    return f"{n} of them only fetch files from it (models, data) and do not call it; {when}"


def _deploy(d) -> str:
    more = f"{d['configs']} configs, e.g. " if d["configs"] > 1 else ""
    detail = f", {d['details'][0]}" if d["configs"] == 1 and d["details"] else ""
    return f"{d['repo']} ({more}{d['evidence']}{detail})"


def sourced(row) -> str:
    return f"source {row['source']}, read {row['as_of']}" if row["source"] else "no source recorded yet"


def eu_entity(row) -> str | None:
    """A fact on its own axis: the entity an EU customer contracts with, when the source names a different one."""
    if not row["eu_entity"]:
        return None
    return f"EU customers contract with {row['eu_entity']} ({row['eu_in']}: {row['eu_kind']}; {row['eu_law']} law)"


def exposure(conn, as_of: str) -> None:
    print(f"\n=== 1. Exposure under the lens: {LENS} ===")
    print(f"    (a lens the reader chooses, not a verdict; through hidden hops; ownership as of {as_of};")
    print("     tests, benchmarks and spikes left out)\n")
    rows = list(conn.execute(EXPOSURE, {"inside": EU, "as_of": as_of}))
    deployed: dict[str, list[dict]] = {}
    for d in conn.execute(EXPOSURE_DEPLOYS, {"inside": EU, "as_of": as_of}):
        deployed.setdefault(d["org"], []).append(d)
    # A host nothing calls still belongs in the list when a repository is deployed on it.
    rows += [{**ds[0], "features": 0, "files": 0, "calling": 0, "repos": [], "called": [], "roles": ["operator"], "through": []}
             for org, ds in deployed.items() if org not in {r["org"] for r in rows}]
    known = [r for r in rows if r["incorporated_in"] != "unknown"]
    for r in known:
        role = "" if r["roles"] == ["operator"] else f" [{', '.join(r['roles'])}]"
        entity = f"{r['entity']}, " if r["entity"] and r["entity"] != r["org"] else ""
        reach = f"{r['features']} features, {r['files']} files in {', '.join(sorted(r['repos']))}" if r["files"] else "no file calls it"
        print(f"  {r['org']} ({entity}{r['incorporated_in']}){role}: {reach}")
        if fetch_only(r):
            print(f"      {fetch_only(r)}")
        if r["files"]:
            print(f"      reached {'by calling' if r['calling'] else 'by fetching files from'}: {', '.join(sorted(r['called']))}")
        if r["org"] in deployed:
            print(f"      deployed on it, by a config file in the repository: {'; '.join(_deploy(d) for d in deployed[r['org']])}")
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


def what_if(conn, org: str, as_of: str, repo: str | None = None) -> None:
    scope = f" (in {repo})" if repo else ""
    print(f"\n=== 2. What if {org} went dark{scope}: features that reach it, and the chain that explains why ===")
    print(f"    (ownership as of {as_of}; fallbacks are not subtracted yet; a documented local alternative is flagged)\n")
    rows = list(conn.execute(WHAT_IF, {"org": org, "as_of": as_of, "repo": repo}))
    for r in rows:
        chain = " -> ".join(r["chain"])
        role = "" if r["role"] == "operator" else f" [{r['role']}]"
        local = f"; {r['files_with_local_alternative']} of them have a local alternative documented" if r["files_with_local_alternative"] else ""
        print(f"  {r['repo']} / {r['feature']}: {chain}{role}")
        print(f"      {r['files']} files ({', '.join(sorted(r['confidence']))} confidence){local}")
        if fetch_only(r):
            print(f"      {fetch_only(r)}")
        print(f"      e.g. {r['example']}")
    deploys = list(conn.execute(WHAT_IF_DEPLOYS, {"org": org, "as_of": as_of, "repo": repo}))
    fronts = list(conn.execute(WHAT_IF_FRONTS, {"org": org, "as_of": as_of, "repo": repo}))
    if not rows:
        print("  no file in the scanned code calls it" if deploys or fronts else "  nothing in the scanned code reaches it")
    else:
        once = ", ".join(f"{r['repo']} {r['files']}" for r in conn.execute(WHAT_IF_FILES, {"org": org, "as_of": as_of, "repo": repo}))
        print(f"  Distinct files (a file on two chains is counted once): {once}")
    if deploys:
        print("\n  Deployed on it (a deploy config in the repository; whether that deployment is live today is not in the code,")
        print("  so where an account has been read, what it showed is on the line below):")
        seen = {(repo_, d["app"]): d for d in conn.execute(OBSERVED) for repo_ in d["repos"]}
        read = {c["service"]: c for c in conn.execute(ACCOUNTS)}
        told = {(a["repo"], a["app"]): a for a in conn.execute(NOT_FOUND) if a["stated"]}
        for r in deploys:
            detail = f" ({r['detail']})" if r["detail"] else ""
            print(f"      {r['repo']}: {' -> '.join(r['chain'])}{detail}; evidence {r['evidence']}")
            app = (r["detail"] or "")[5:] if (r["detail"] or "").startswith("app: ") else None
            if (r["repo"], app) in seen:
                print(f"          account, read {seen[(r['repo'], app)]['read']}: {observed(seen[(r['repo'], app)])}")
            elif (r["repo"], app) in told:
                print(f"          not in the organisations read; {stated(told[(r['repo'], app)])}")
            elif app and r["chain"][0] in read:
                print("          account: not in the organisations read")
    if fronts:
        print("\n  In front of it (not in the code: a hostname in a connected account leads to an app the repository deploys):")
        for f in fronts:
            how = "requests pass through it" if f["mode"] == "proxied" else "it answers the name only"
            print(f"      {f['repo']}: {f['host']} -> app {f['app']}; {how}; evidence {f['evidence']}")
    placed = list(conn.execute(WHAT_IF_REGIONS, {"org": org, "as_of": as_of, "repo": repo}))
    if placed:
        print(f"\n  Also running in a region of a cloud {org} operates, by the repository's own account")
        print("  (the provider's chain does not say so; the repository does):")
        for r in placed:
            how = "found by the agent, quote checked against the file" if r["confidence"] == "agent" else f"{r['confidence']} confidence"
            where = f" ({r['place']})" if r["place"] else ""
            print(f"      {r['repo']}: {r['service']} in {r['code']}{where}, {r['files']} files; {r['evidence']}: \"{r['text']}\"  [{how}]")
    near = list(conn.execute(OPEN_NEAR, {"org": org, "as_of": as_of, "repo": repo}))
    if near:
        print("\n  Not evidenced, on this answer's path (open questions; `python -m memory show <id>`):")
        for r in near[:12]:
            print(f"      {r['id']}: {r['text']}" + (f"  [searched {r['looks']}x, nothing found]" if r["looks"] else ""))
        if len(near) > 12:
            print(f"      and {len(near) - 12} more")
    unknown = next(iter(conn.execute(UNKNOWN_SETTINGS, {"repo": repo})))
    if unknown["n"]:
        scope = f"in {repo} " if repo else ""
        print(f"  {unknown['n']} setting{'s' if unknown['n'] != 1 else ''} {scope}with nobody evidenced behind, so possibly further paths: {', '.join(unknown['ids'])}{' …' if unknown['n'] > 8 else ''}")
    aside = list(conn.execute(ASIDE, {"org": org, "as_of": as_of, "repo": repo})) + (list(conn.execute(ASIDE_CALLS, {"org": org, "as_of": as_of, "repo": repo})) if rows else [])
    if aside:
        print("\n  Set aside, not counted here (benchmark, probe and spike scripts, recognised by their path):")
        for r in aside:
            one = r["files"] == 1
            how = f"call{'s' if one else ''} {r['callee']}" if r["callee"] else f"reach{'es' if one else ''} it"
            print(f"      {r['repo']}: {r['files']} script{'' if one else 's'} {how}, e.g. {r['example']}")
    if not rows:
        return

    behind: dict[str, list[tuple[int, int]]] = {}
    for r in conn.execute(BEHIND, {"org": org, "as_of": as_of, "repo": repo}):
        behind.setdefault(r["repo"], []).append((r["hops"], r["files"]))
    if behind:
        print("\n  Behind those files, following imports (a file that imports one of them, and so on):")
        for name, steps in sorted(behind.items()):  # not `repo`: the queries below still need the argument
            total = sum(n for _, n in steps)
            spread = ", ".join(f"{n} at {h}" for h, n in steps)
            print(f"      {name}: {total} more files, by imports away: {spread}")

    across = list(conn.execute(ACROSS, {"org": org, "as_of": as_of, "repo": repo}))
    if across:
        print("\n  Across repositories (a file names the address of an app that another repository deploys;")
        print("  the call reaches whatever that repository's code reaches, which request needs what is not modelled):")
        for r in across:
            more = f"; {r['behind']} more files import them, up to {r['deepest']} imports away" if r["behind"] else ""
            print(f"      {r['caller']} -> {r['callee']} ({', '.join(sorted(r['apps']))}): {r['files']} files ({', '.join(sorted(r['confidence']))} confidence){more}")
            print(f"          e.g. {r['example']}")
        for r in conn.execute(LONGEST, {"org": org, "as_of": as_of, "repo": repo}):
            print("\n  The longest chain, end to end:")
            for step in r["imports"][:-1]:
                print(f"      {r['caller']}/{step}  imports")
            print(f"      {r['caller']}/{r['imports'][-1]}  calls the app {r['app']}  ({r['call_evidence']})")
            print(f"      {r['callee']}/{r['file']}  reaches {r['chain'][0]}  ({r['use_evidence']}, {r['via']})")
            print(f"      {' -> '.join(r['chain'])}")


def memory(conn) -> None:
    print("\n=== 3. What the memory holds: what is not known, what was found, and what is reused ===\n")
    status = {r["status"]: r["n"] for r in conn.execute("MATCH (q:Question) RETURN q.status AS status, count(*) AS n")}
    if not status:
        print("  no questions in this store (it was built before the memory existed; scan again)")
        return
    kinds = list(conn.execute("MATCH (q:Question {status: 'open'}) RETURN q.kind AS kind, count(*) AS n ORDER BY n DESC"))
    print(f"  {sum(status.values())} questions on record: " + ", ".join(f"{n} {s}" for s, n in sorted(status.items(), key=lambda x: -x[1])))
    print("  still open, by kind: " + ", ".join(f"{r['n']} {r['kind']}" for r in kinds))
    facts = list(conn.execute(
        "MATCH (f:Fact)-[:ANSWERS]->(q:Question) RETURN f.id AS id, f.value AS value, f.evidence AS evidence, f.quote AS quote, "
        "f.checked AS checked, f.as_of AS on, f.by AS by, q.id AS qid, q.text AS text ORDER BY toInteger(substring(f.id, 1))"))
    if facts:
        print("\n  Found since the scan (a fact changes the graph only when its quote was checked against the file):")
    for r in facts:
        how = "checked against the file" if r["checked"] else "quoted from a page, not re-checked, so the graph's own facts are unchanged"
        print(f"      {r['id']} answers {r['qid']}: {r['text']}")
        print(f"          {r['value']}  ({r['by']}, {r['on']}; {how})")
        print(f"          {r['evidence']}: \"{r['quote']}\"")
    looks = next(iter(conn.execute("MATCH (l:Look) RETURN count(l) AS n")))["n"]
    if looks:
        print(f"\n  Searched and found nothing, on record so it is not searched again: {looks} searches")
    repos = list(conn.execute("MATCH (r:Repo) WHERE r.scan_order IS NOT NULL RETURN r.name AS repo, size(r.providers) AS providers, "
                              "size(r.providers_new) AS new, r.providers_new AS names ORDER BY r.scan_order"))
    if repos:
        print("\n  Provider facts are looked up once and reused (repositories in scan order):")
        for r in repos:
            new = f"{r['new']} new ({', '.join(r['names'])})" if r["new"] else "nothing new to look up"
            print(f"      {r['repo']}: {r['providers']} provider{'' if r['providers'] == 1 else 's'}, {r['providers'] - r['new']} already in memory, {new}")
        need, looked = sum(r["providers"] for r in repos), sum(r["new"] for r in repos)
        print(f"      in all: {need} provider needs across {len(repos)} repositories were met by {looked} lookups")


# ---- what an account shows, beside what the code declares

ACCOUNTS = """
MATCH (c:Account)-[:WITH]->(s:Service) OPTIONAL MATCH (c)-[:RUNS]->(d:Deployment)
WITH c, s, count(d) AS apps OPTIONAL MATCH (c)-[:HOLDS]->(z:Zone) OPTIONAL MATCH (z)-[:HAS_HOST]->(h:Host)
RETURN c.org AS org, s.name AS service, c.read AS read, c.by AS by, apps, count(DISTINCT z) AS zones, count(DISTINCT h) AS hosts
ORDER BY service, org
"""
ZONES = "MATCH (z:Zone) RETURN z.name AS zone, z.mail AS mail, z.senders AS senders ORDER BY zone"
HOSTS = """
MATCH (z:Zone)-[:HAS_HOST]->(h:Host)
OPTIONAL MATCH (h)-[p:POINTS_TO]->(t) OPTIONAL MATCH (a:Asset)-[:OBSERVED_AS]->(t) OPTIONAL MATCH (t)-[:BUILT_FROM]->(b:Repo)
RETURN z.name AS zone, h.name AS host, h.proxied AS proxied, h.target AS target, labels(t)[0] AS kind, t.name AS leads_to,
       collect(DISTINCT a.repo) + collect(DISTINCT b.name) AS repos, p.basis AS basis
ORDER BY zone, host
"""
WHAT_IF_FRONTS = f"""
MATCH (repo:Repo)-[f:FRONTED_BY]->(s:Service)
MATCH p = (s)-{HOPS}->{{0,3}}(t:Service)-[:OPERATED_BY]->(o:Org)
WHERE (o.name = $org OR EXISTS {{ (o)-[own:ACQUIRED_BY WHERE {DATED.format(q='own')}]->{{1,3}}(:Org {{name: $org}}) }})
  AND ($repo IS NULL OR repo.name = $repo)
RETURN repo.name AS repo, f.host AS host, f.mode AS mode, f.app AS app, f.evidence AS evidence, [n IN nodes(p) | n.name] AS chain
ORDER BY repo, host
"""
OBSERVED = """
MATCH (c:Account)-[:RUNS]->(d:Deployment)
OPTIONAL MATCH (d)-[i:RUNS_IN]->(g:Region)
WITH c, d, collect(g.code) AS codes, collect(i.machines) AS counts, collect(i.started) AS up
OPTIONAL MATCH (a:Asset)-[:OBSERVED_AS]->(d) OPTIONAL MATCH (a)-[:IN]->(dg:Region)
WITH c, d, codes, counts, up, collect(DISTINCT a.repo) AS repos, collect(DISTINCT dg.code) AS declared
OPTIONAL MATCH (d)-[:BUILT_FROM]->(r:Repo)
RETURN c.org AS org, d.name AS app, d.status AS status, d.machines AS machines, d.started AS started, codes, counts, up,
       repos, declared, d.built_from AS built_from, d.commit AS commit, r.commit AS scanned, d.last_release AS released,
       d.read AS read, size(d.secret_names) AS secrets, d.kind AS kind
ORDER BY org, app
"""
NOT_FOUND = """
MATCH (a:Asset {kind: 'deploy'})-[:OF]->(s:Service)<-[:WITH]-(c:Account)
WHERE NOT EXISTS { (a)-[:OBSERVED_AS]->(:Deployment) }
OPTIONAL MATCH (a)-[:IN]->(g:Region)
OPTIONAL MATCH (f:File)-[:CALLS {app: a.name}]->(:Repo {name: a.repo}) WHERE NOT f.test AND NOT f.probe
RETURN a.repo AS repo, a.name AS app, s.name AS service, collect(DISTINCT g.code) AS declared, collect(DISTINCT c.org) AS orgs,
       a.stated AS stated, a.stated_text AS text, a.stated_by AS by, a.stated_on AS said_on, count(DISTINCT f) AS callers
ORDER BY repo, app
"""
# Settings the code reads on its way to a provider, against the names the running apps have set.
SETTINGS = """
MATCH (a:Asset)-[:OBSERVED_AS]->(d:Deployment)
WITH a.repo AS repo, collect(DISTINCT d) AS apps
MATCH (:Repo {name: repo})-[:HAS]->(:Feature)<-[:PART_OF]-(f:File)-[u:USES]->(s:Service)
WHERE u.via STARTS WITH 'env ' AND NOT f.test AND NOT f.probe
WITH repo, apps, s, substring(u.via, 4) AS name, count(DISTINCT f) AS files
RETURN repo, s.name AS service, s.kind AS kind, name, files,
       [d IN apps WHERE name IN d.secret_names OR name IN d.env_names | d.name] AS set_in,
       [d IN apps | d.name] AS apps, reduce(all = [], d IN apps | all + d.secret_names) AS secrets
ORDER BY repo, service, name
"""


def observed(d) -> str:
    """One line for what an account showed of an app."""
    if d["kind"] == "pages":
        return f"a Pages project, {d['status']}"
    if not d["machines"]:
        up = "no machines"
    else:
        where = ", ".join(f"{code} x{n}" for code, n in zip(d["codes"], d["counts"]))
        up = f"{d['started']} of {d['machines']} machine{'' if d['machines'] == 1 else 's'} started, in {where}"
    return f"{d['status']}, {up}; last release {d['released'] or 'not on record'}"


def stated(a) -> str:
    return f"{a['stated']}, {a['by']} said on {a['said_on']}: \"{a['text']}\""


def account(conn) -> None:
    print("\n=== 4. What the account shows, beside what the code declares ===")
    accounts = list(conn.execute(ACCOUNTS))
    if not accounts:
        print("    no account has been read (uv run python -m account fly <organisation>)")
        return
    print("    (read-only listings; setting names only, never values; started machines are counted at the moment of the read,")
    print("     and an app set to start on demand can show none)")
    print("    A setting baked into an image at build time is not in the account, so 'set in none' can also mean that.")
    for c in accounts:
        holds = f"{c['zones']} zones, {c['hosts']} hostnames" + (f", {c['apps']} Pages projects" if c["apps"] else "") if c["zones"] else f"{c['apps']} apps"
        print(f"    {c['service']} {'account' if c['zones'] else 'organisation'} {c['org']}: {holds}, {c['by']}, read {c['read']}")
    rows = list(conn.execute(OBSERVED))
    print("\n  Running, and declared by a scanned repository:")
    for d in (d for d in rows if d["repos"]):
        print(f"      {d['app']} ({', '.join(d['repos'])}): {observed(d)}")
        if d["codes"] and sorted(d["codes"]) != sorted(d["declared"]):
            print(f"          differs: the deploy config names {', '.join(d['declared']) or 'no region'}; machines run in {', '.join(sorted(d['codes']))}")
        if d["commit"] and d["scanned"] and d["commit"] != d["scanned"]:
            print(f"          differs: the running image was built from commit {d['commit']} of {d['built_from']}; the scan read {d['scanned']}")
        elif d["commit"] and d["scanned"]:
            print(f"          the running image was built from the commit the scan read ({d['commit']})")
        elif d["machines"] and not d["commit"]:
            print("          the image carries no label naming the repository or commit it was built from")
    undeclared = [d for d in rows if not d["repos"]]
    if undeclared:
        print("\n  Running, and declared by no scanned repository (so nothing in the graph says what it reaches):")
        for d in undeclared:
            built = f"; image built from {d['built_from']}" if d["built_from"] else ""
            print(f"      {d['app']} ({d['org']}): {observed(d)}; {d['secrets']} secret name{'' if d['secrets'] == 1 else 's'} set{built}")
    missing = list(conn.execute(NOT_FOUND))
    said = [a for a in missing if a["stated"]]
    if said:
        print("\n  Declared by a deploy config, not in the organisations read, and stated by the owner (a statement, not a read):")
        for a in said:
            called = f"; {a['callers']} file{'' if a['callers'] == 1 else 's'} in other repositories name its address" if a["callers"] else ""
            print(f"      {a['app']} ({a['repo']}): config names {', '.join(a['declared']) or 'no region'}; {stated(a)}{called}")
    unknown = [a for a in missing if not a["stated"]]
    if unknown:
        print("\n  Declared by a deploy config, and not in the organisations read (it may run in one not read, or not at all):")
        for a in unknown:
            print(f"      {a['app']} ({a['repo']}): config names {', '.join(a['declared']) or 'no region'}; read: {', '.join(sorted(a['orgs']))}")
    hostnames(conn)
    by_repo: dict[str, list] = {}
    for r in conn.execute(SETTINGS):
        by_repo.setdefault(r["repo"], []).append(r)
    if by_repo:
        print("\n  Settings the code reads on the way to a provider, against the names set in the running apps:")
    for repo, names in by_repo.items():
        print(f"      {repo} (apps read: {', '.join(names[0]['apps'])})")
        hosted = [n for n in names if n["kind"] == "hosted"]
        for label, keep in (("set", lambda n: n["set_in"]), ("read by the code, set in none of them", lambda n: not n["set_in"])):
            services: dict[str, list[str]] = {}
            for n in hosted:
                if keep(n):
                    services.setdefault(n["service"], []).append(n["name"])
            if services:
                print(f"          {label}: " + "; ".join(f"{svc} ({', '.join(sorted(set(v)))})" for svc, v in sorted(services.items())))
        tied = {n["name"] for n in names}
        loose = sorted(set(names[0]["secrets"]) - tied)
        if loose:
            print(f"          set in the account, tied to no provider by the scan: {', '.join(loose)}")


def hostnames(conn) -> None:
    hosts = list(conn.execute(HOSTS))
    if not hosts:
        return
    print("\n  Hostnames in a connected DNS account, and what each leads to (addresses are not kept):")
    notes = {z["zone"]: z for z in conn.execute(ZONES)}
    zone = None
    for h in hosts:
        if h["zone"] != zone:
            zone = h["zone"]
            z = notes.get(zone) or {}
            mail = f"; mail handled by {', '.join(z['mail'])}" if z.get("mail") else ""
            senders = f"; may send mail: {', '.join(z['senders'])}" if z.get("senders") else ""
            print(f"      {zone}{mail}{senders}")
        how = "proxied through it" if h["proxied"] else "DNS only"
        if h["kind"] == "Deployment":
            repos = sorted(set(h["repos"]))
            leads = f"the app {h['leads_to']}" + (f" ({', '.join(repos)})" if repos else " (no scanned repository)") + f", because {h['basis']}"
        elif h["kind"] == "Service":
            leads = f"{h['leads_to']}, because {h['basis']}"
        else:
            leads = (f"{h['target']}, " if h["target"] else "an address, ") + "which nothing read so far explains"
        print(f"          {h['host']}: {how} -> {leads}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--store", default="stack.rl")
    ap.add_argument("--org", action="append", help="organisation for query 2 (repeatable; default Amazon)")
    ap.add_argument("--as-of", default=date.today().isoformat(), metavar="YYYY-MM-DD",
                    help="follow ownership as it stood on this date (default: today)")
    ap.add_argument("--repo", help="answer query 2 for one repository only")
    ap.add_argument("--only", choices=("exposure", "what-if", "memory", "account"), help="run one query")
    args = ap.parse_args()
    conn = relate.connect(args.store, read_only=True)
    if args.only in (None, "exposure"):
        exposure(conn, args.as_of)
    if args.only in (None, "what-if"):
        for org in args.org or ["Amazon"]:
            what_if(conn, org, args.as_of, args.repo)
    if args.only in (None, "memory"):
        memory(conn)
    if args.only in (None, "account"):
        account(conn)
    conn.close()


if __name__ == "__main__":
    main()
