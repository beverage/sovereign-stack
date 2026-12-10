"""Queries over the store. Opens it read-only, so it can run beside anything else.

    uv run python queries.py                    # query 1, then query 2 for Amazon
    uv run python queries.py --org "Anthropic"  # query 2 for another organisation
    uv run python queries.py --only workspaces  # what each workspace holds, what is in none, what crosses
    uv run python queries.py --workspace hackathons --only what-if --org "Anthropic"   # one workspace only
    uv run python queries.py --only coverage    # where an account has been read, and where nobody has looked

Preliminary: queries 1 and 2 of the five planned. Fallbacks are not modelled yet, so query 2
lists what is *reachable* from an organisation and flags a documented local alternative
instead of subtracting it. Query 2 then follows the dependency outwards: through imports inside
a repository, and across repositories where one calls an app another deploys.
"""
from __future__ import annotations

import argparse
from datetime import date

import relate

import connectors
import workspaces

# The lens is a choice, stated on screen, never implied. This default is one reading of "exposed".
# It judges the group parent: the operator itself, or whoever acquired it. The entity an EU customer
# contracts with (Amazon's Luxembourg company, Anthropic's Irish one) is shown beside it as a separate fact.
LENS = "the operator's group parent is incorporated outside the EU"
EU = ["AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT", "LV", "LT", "LU",
      "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE"]

# The hops a what-if follows: routes a request takes, and the registry a service's hostnames are named under (if it
# goes dark, the names stop resolving). CONTROL leaves the registry out: the lens above is about who controls the
# provider, and a registry controls a name, not the provider.
HOPS = "[:ROUTES_TO|SERVES|HOSTED_ON|NAMED_UNDER]"
CONTROL = "[:ROUTES_TO|SERVES|HOSTED_ON]"
# Ownership is a dated fact: an acquisition counts only from its date, so the same question can be asked
# of last year. An acquisition with no date on record counts always.
DATED = "coalesce({q}.date, '') <= $as_of"
# A use is marked by what its evidence shows: 'download' when it is the address of a file to fetch (model
# weights, a dataset), 'call' otherwise. Both reach the provider; only a call needs it on every request.
# A store built before the mark existed has none, and every use in it reads as a call.
CALLS_IT = "coalesce(u.mode, 'call') = 'call'"
# A use the code confirms, as against a candidate: a provider that only prose names, for a setting whose name
# names no provider (scan/attribute.py). A candidate still reaches the provider, so it stays in every reach
# below, and is counted apart: "N files, M of them only through a candidate". A store built before the mark
# existed has none, and every use in it reads as confirmed.
CONFIRMED = "u.candidate IS NULL"
# Code in a feature that reaches a hosted service. Test files are left out, and so are benchmark,
# probe and spike scripts (File.probe): both are recognised by path, and their links stay in the graph.
REACH = """
MATCH (repo:Repo)-[:HAS]->(feat:Feature)<-[:PART_OF]-(f:File)-[u:USES]->(s:Service {kind: 'hosted'})
WHERE NOT f.test AND NOT f.probe
"""

EXPOSURE = REACH + f"""
MATCH (s)-{CONTROL}->{{0,3}}(t:Service)-[b:OPERATED_BY]->(op:Org)-[up:ACQUIRED_BY WHERE {DATED.format(q='up')}]->{{0,3}}(o:Org)
WHERE NOT EXISTS {{ (o)-[later:ACQUIRED_BY]->(:Org) WHERE {DATED.format(q='later')} }} AND NOT o.incorporated_in IN $inside
RETURN o.name AS org, o.incorporated_in AS incorporated_in, o.source AS source, o.as_of AS as_of,
       o.entity AS entity, o.located_in AS located_in, o.location_kind AS location_kind,
       o.eu_entity AS eu_entity, o.eu_entity_located_in AS eu_in, o.eu_location_kind AS eu_kind,
       o.eu_contract_law AS eu_law,
       collect(DISTINCT CASE WHEN op <> o THEN op.name + ' (' + op.incorporated_in + ')' END) AS through,
       collect(DISTINCT b.role) AS roles, count(DISTINCT feat) AS features, count(DISTINCT f) AS files,
       count(DISTINCT CASE WHEN {CALLS_IT} THEN f END) AS calling,
       count(DISTINCT CASE WHEN {CONFIRMED} THEN f END) AS confirmed,
       collect(DISTINCT CASE WHEN NOT ({CONFIRMED}) THEN s.name END) AS candidates,
       collect(DISTINCT repo.name) AS repos, collect(DISTINCT s.name) AS called
ORDER BY features DESC, org
"""

# Where repositories are deployed, under the same lens. A deploy config is not a file that calls anything,
# so the reach above misses it: a project can call only European providers and still run on a host
# whose group parent is elsewhere.
EXPOSURE_DEPLOYS = f"""
MATCH (repo:Repo)-[d:DEPLOYS_TO]->(s:Service {{kind: 'hosted'}})
MATCH (s)-{CONTROL}->{{0,3}}(t:Service)-[:OPERATED_BY]->(op:Org)-[up:ACQUIRED_BY WHERE {DATED.format(q='up')}]->{{0,3}}(o:Org)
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
       count(DISTINCT CASE WHEN {CALLS_IT} THEN f END) AS calling,
       count(DISTINCT CASE WHEN {CONFIRMED} THEN f END) AS confirmed, min(u.candidate) AS candidate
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
WHAT_IF_FILES = WHAT_IF[:WHAT_IF.index("RETURN")] + (
    f"RETURN repo.name AS repo, count(DISTINCT f) AS files, count(DISTINCT CASE WHEN {CONFIRMED} THEN f END) AS confirmed "
    "ORDER BY repo")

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
OPTIONAL MATCH (t)-[:OF]->(sv:Service)
RETURN q.id AS id, q.text AS text, q.looks AS looks, sv.region_set AS region_set ORDER BY toInteger(substring(q.id, 1))
"""
# What would settle a missing region, by who decides where the service runs (seed/providers.toml, region_set).
# The classification is ours, with no source recorded yet, and the answer says so once.
SETTLES = {
    "customer": "the customer picks the region: a config, an account read or the host name could say which",
    "provider": "the provider decides, for every customer: one fact from the provider would settle it everywhere",
    "off-path": "not on the path of a request the code makes (builds, signing, distribution)",
}
# What public DNS showed for the hostname a question's repository writes (resolve/, saved reads). It never
# answers the question: a DNS region is one asker's answer on one day, a front says who fronts the name,
# and a registry's holder says whose address it is. The answer prints it under the question, as that.
DNS_NEAR = """
MATCH (q:Question)-[:ABOUT]->(:Asset)-[:RESOLVED_AS]->(r:Resolution) WHERE q.id IN $ids
OPTIONAL MATCH (r)-[:ANSWERS_IN]->(g:Region)
OPTIONAL MATCH (r)-[:FRONTED_BY]->(fo:Org)
OPTIONAL MATCH (r)-[h:ANSWERS_FROM {shows: 'holder'}]->(ho:Org)
RETURN q.id AS id, r.name AS host, r.read AS read, collect(DISTINCT g.cloud + '|' + g.code + '|' + coalesce(g.label, '')) AS regions,
       collect(DISTINCT fo.name) AS fronts, collect(DISTINCT ho.name) AS holders
ORDER BY id, host
"""
DNS_SAYS = {
    "regions": "one asker's answer on that day, not what the code states: the question stays open",
    "fronts": "that says who fronts the name, not where the service behind it runs",
    "holders": "that says whose address it is, not where the machine stands",
}


# Lines of a project's own prose the agent recorded (memory says): what the documents say about a dependency
# on this answer, beside what the code shows. They change no edge; the answer quotes them as they are.
DOCS_NEAR = """
MATCH (d:Fact {kind: 'document'})-[:ABOUT]->(r:Repo), (d)-[:NAMES]->(s:Service)
WHERE r.name IN $repos AND s.name IN $services
RETURN r.name AS repo, d.id AS id, d.evidence AS evidence, d.quote AS quote, d.setting AS setting,
       collect(DISTINCT s.name) AS names
ORDER BY repo, toInteger(substring(d.id, 1))
"""

CLOUDS = {"aws": "AWS", "gcp": "Google Cloud", "azure": "Azure"}


def dns_region(key: str) -> str:
    """'aws|eu-central-1|Europe (Frankfurt)' as 'AWS eu-central-1, Europe (Frankfurt)'."""
    cloud, code, label = (key.split("|") + ["", ""])[:3]
    return f"{CLOUDS.get(cloud, cloud)} {code}" + (f", {label}" if label else "")


def dns_line(r: dict) -> str:
    """One saved DNS read, said as what it shows and no more."""
    if r["regions"]:
        what, says = "answered in " + "; ".join(dns_region(k) for k in r["regions"]), DNS_SAYS["regions"]
    elif r["fronts"]:
        what, says = "fronted by " + ", ".join(r["fronts"]), DNS_SAYS["fronts"]
    elif r["holders"]:
        what, says = "address held by " + ", ".join(r["holders"]) + " (per the registry)", DNS_SAYS["holders"]
    else:
        what, says = "no answer that names a provider", "nothing to read from it"
    return f"public DNS, {r['read']}: {r['host']} {what}; {says}"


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

# A call leads on: the app that is called is deployed from a repository, and a file in that repository may
# call a further app, up to three more times. The link from one call to the next is the repository, not a
# path through its code: which request needs which call is not modelled.
ONWARD = "((:Repo)-[:HAS]->(:Feature)<-[:PART_OF]-(k:File)-[e:CALLS]->(b:Repo) WHERE NOT k.test AND NOT k.probe){0,3}"

# Other repositories whose code calls an app deployed by a repository that reaches $org, or by one whose
# own code calls on to such a repository. `onward` is the shortest way on from the app that is called:
# empty when its repository reaches $org itself.
ACROSS = DIRECT + f"""
UNWIND direct AS f WITH collect(DISTINCT f.repo) AS reaching
MATCH (c:File)-[call:CALLS]->(mid:Repo) WHERE NOT c.test AND NOT c.probe
MATCH (mid) {ONWARD} (last:Repo) WHERE last.name IN reaching
WITH c, call, mid, [x IN b | x.name] AS onward ORDER BY size(onward), reduce(way = '', x IN b | way + '/' + x.name)
WITH c, call, mid, head(collect(onward)) AS onward
OPTIONAL MATCH p = ANY SHORTEST (g:File)-[:IMPORTS]->+(c) WHERE NOT g.test AND NOT g.probe
RETURN c.repo AS caller, mid.name AS callee, onward, count(DISTINCT c) AS files, count(DISTINCT g) AS behind,
       max(length(p)) AS deepest, collect(DISTINCT call.app) AS apps, collect(DISTINCT call.confidence) AS confidence,
       min(call.evidence + '  (' + call.via + ')  because  ' + call.basis) AS example
ORDER BY size(onward), caller, callee
"""

# One chain end to end, the longest: a file, the imports that lead to the calling file, the app it
# calls, any further apps called from that app's repository, a file in the last repository that reaches
# the provider, and the provider chain. The chain through the most of our own apps comes first, then the
# one with the most imports. With $repo, it is a chain that ends in that repository.
LONGEST = f"""
MATCH (c:File)-[call:CALLS]->(r:Repo) WHERE NOT c.test AND NOT c.probe
MATCH (r) {ONWARD} (last:Repo)
MATCH (f:File {{repo: last.name}})-[u:USES]->(s:Service {{kind: 'hosted'}})
WHERE NOT f.test AND NOT f.probe AND ($repo IS NULL OR last.name = $repo)
MATCH q = (s)-{HOPS}->{{0,3}}(:Service)-[:OPERATED_BY]->(o:Org)
WHERE (o.name = $org OR EXISTS {{ (o)-[own:ACQUIRED_BY WHERE {DATED.format(q='own')}]->{{1,3}}(:Org {{name: $org}}) }})
MATCH p = ANY SHORTEST (g:File)-[:IMPORTS]->+(c) WHERE NOT g.test AND NOT g.probe
RETURN g.repo AS caller, [n IN nodes(p) | n.path] AS imports, call.evidence AS call_evidence, call.app AS app,
       r.name AS callee, [x IN k | x.repo + '/' + x.path] AS onward_files, [x IN e | x.app] AS onward_apps,
       [x IN e | x.evidence] AS onward_evidence, [x IN b | x.name] AS onward_repos,
       last.name AS reaches_from, f.path AS file, u.evidence AS use_evidence, u.via AS via, [n IN nodes(q) | n.name] AS chain
ORDER BY size(k) DESC, length(p) DESC, size(chain) DESC, COUNT {{ (:File)-[:IMPORTS]->(f) }} DESC, caller,
         reduce(way = '', x IN k | way + '/' + x.path), file LIMIT 1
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


def exposure(conn, as_of: str, ws: dict | None = None) -> None:
    print(f"\n=== 1. Exposure under the lens: {LENS} ===")
    print(f"    (a lens the reader chooses, not a verdict; through hidden hops; ownership as of {as_of};")
    print("     tests, benchmarks and spikes left out" + (f"; only the workspace {ws['label']}" if ws else "") + ")\n")
    rows = ask(conn, EXPOSURE, {"inside": EU, "as_of": as_of}, ws)
    deployed: dict[str, list[dict]] = {}
    for d in ask(conn, EXPOSURE_DEPLOYS, {"inside": EU, "as_of": as_of}, ws):
        deployed.setdefault(d["org"], []).append(d)
    # A host nothing calls still belongs in the list when a repository is deployed on it.
    rows += [{**ds[0], "features": 0, "files": 0, "calling": 0, "confirmed": 0, "candidates": [], "repos": [], "called": [],
              "roles": ["operator"], "through": []}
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
        if r["confirmed"] < r["files"]:
            print(f"      {r['files'] - r['confirmed']} of the files only through a candidate (documented, not confirmed): "
                  f"{', '.join(sorted(c for c in r['candidates'] if c))}")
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


def candidate_only(row) -> str | None:
    """What to say when some of the files reach the provider only through a candidate: a provider the documents
    name for a setting, which nothing in the code confirms."""
    n = row["files"] - row["confirmed"]
    if not n:
        return None
    how = "only through a candidate (documented, not confirmed by the code or an account)"
    lead = "all of them" if n == row["files"] else f"{n} of them"
    return f"{lead} {how}" + (f": {row['candidate'].removeprefix('documented, not confirmed: ')}" if row.get("candidate") else "")


def what_if(conn, org: str, as_of: str, repo: str | None = None, ws: dict | None = None) -> None:
    scope = (f" (in {repo})" if repo else "") + (f" (workspace {ws['label']})" if ws else "")
    p = {"org": org, "as_of": as_of, "repo": repo}
    print(f"\n=== 2. What if {org} went dark{scope}: features that reach it, and the chain that explains why ===")
    print(f"    (ownership as of {as_of}; fallbacks are not subtracted yet; a documented local alternative is flagged)" + (
        f"\n    (only files in the {len(ws['repos'])} repositories of the workspace {ws['label']} are counted;"
        "\n     a call that leaves the workspace is kept, and named as a crossing)" if ws else "") + "\n")
    rows = ask(conn, WHAT_IF, p, ws)
    for r in rows:
        chain = " -> ".join(r["chain"])
        role = "" if r["role"] == "operator" else f" [{r['role']}]"
        local = f"; {r['files_with_local_alternative']} of them have a local alternative documented" if r["files_with_local_alternative"] else ""
        print(f"  {r['repo']} / {r['feature']}: {chain}{role}")
        print(f"      {r['files']} files ({', '.join(sorted(r['confidence']))} confidence){local}")
        if fetch_only(r):
            print(f"      {fetch_only(r)}")
        if candidate_only(r):
            print(f"      {candidate_only(r)}")
        print(f"      e.g. {r['example']}")
    deploys = ask(conn, WHAT_IF_DEPLOYS, p, ws)
    fronts = ask(conn, WHAT_IF_FRONTS, p, ws)
    runs = ask(conn, WHAT_IF_RUNS, p, ws)
    # a zone belongs to a workspace, not to a repository: shown for a workspace, and left out for one repository
    zones = [] if repo else [z for z in conn.execute(WHAT_IF_ZONES, {"org": org, "as_of": as_of}) if ws is None or z["zone"] in ws["zones"]]
    holds = held(conn, org, as_of, ws, repo)
    # In a workspace a call can reach the organisation through another workspace's code, with no file of its own that does.
    across = ask(conn, ACROSS, p, ws) if rows or ws else []
    if not rows and ws:
        print("  no file in this workspace calls it directly" if deploys or fronts or runs or across or zones or holds else "  nothing in this workspace reaches it")
    elif not rows:
        print("  no file in the scanned code calls it" if deploys or fronts or runs or zones or holds else "  nothing in the scanned code reaches it")
    else:
        once = ", ".join(f"{r['repo']} {r['files']}" + (f" ({r['files'] - r['confirmed']} only through a candidate)" if r["confirmed"] < r["files"] else "")
                         for r in ask(conn, WHAT_IF_FILES, p, ws))
        print(f"  Distinct files (a file on two chains is counted once): {once}")
        on_path: dict[str, set] = {}
        for r in rows:
            on_path.setdefault(r["repo"], set()).update(r["chain"])
        docs = [d for d in ask(conn, DOCS_NEAR, {"repos": list(on_path), "services": sorted(set().union(*on_path.values()))})
                if set(d["names"]) & on_path[d["repo"]]]
        if docs:
            print("\n  What the projects' own documents say about these (lines the agent recorded, each checked against the file;")
            print("  they change nothing the code shows):")
            for d in docs:
                about = ", ".join(d["names"]) + (f", for {d['setting']}" if d["setting"] else "")
                print(f"      {d['evidence']}: \"{d['quote']}\"  [{about}; {d['id']}]")
    if deploys:
        print("\n  Deployed on it (a deploy config in the repository; whether that deployment is live today is not in the code,")
        print("  so where an account has been read, what it showed is on the line below):")
        seen = {(repo_, d["app"]): d for d in ask(conn, OBSERVED, None, ws) for repo_ in d["repos"]}
        read = {c["service"]: c for c in accounts_read(conn, ws) if c["whole"]}
        told = {(a["repo"], a["app"]): a for a in ask(conn, NOT_FOUND, None, ws) if a["stated"]}
        # a vercel.json names no project: the account's project is found by repository and service
        projects = {(repo_, d["service"]): d for d in ask(conn, OBSERVED, None, ws) if d["kind"] == "project" for repo_ in d["repos"]}
        for r in deploys:
            detail = f" ({r['detail']})" if r["detail"] else ""
            print(f"      {r['repo']}: {' -> '.join(r['chain'])}{detail}; evidence {r['evidence']}")
            app = (r["detail"] or "")[5:] if (r["detail"] or "").startswith("app: ") else None
            if (r["repo"], app) in seen:
                print(f"          account, read {seen[(r['repo'], app)]['read']}: {observed(seen[(r['repo'], app)])}")
            elif (r["repo"], r["chain"][0]) in projects:
                print(f"          account, read {projects[(r['repo'], r['chain'][0])]['read']}: {observed(projects[(r['repo'], r['chain'][0])])}")
            elif (r["repo"], app) in told:
                print(f"          not in the organisations read; {stated(told[(r['repo'], app)])}")
            elif app and r["chain"][0] in read:
                print("          account: not in the organisations read")
    if fronts:
        print("\n  In front of it (not in the code: a hostname in a connected account leads to an app the repository deploys):")
        for f in fronts:
            how = "requests pass through it" if f["mode"] == "proxied" else "it answers the name only"
            to = f"app {f['app']}" if f["app"] else "this repository, on the owner's word"
            also = f"; {f['by']} also said on {f['said_on']}: \"{f['text']}\"" if f["text"] and f["basis"] != "stated" else ""
            print(f"      {f['repo']}: {f['host']} -> {to}; {how}; evidence {f['evidence']}{also}")
    if zones:
        print("\n  Named in a zone (not in the code: the zone's own records, or the registry of its ending):")
        says = {"RECEIVES_MAIL_AT": "receives its mail at", "SENDS_MAIL_VIA": "may send its mail through",
                "CERTIFICATES_FROM": "may have its certificates issued by", "NAMED_UNDER": "is a name under"}
        seen_z = set()
        for z in zones:
            if (z["zone"], z["rel"], z["service"]) in seen_z:
                continue
            seen_z.add((z["zone"], z["rel"], z["service"]))
            names = f" ({', '.join(z['names'])})" if z["names"] else ""
            print(f"      {z['zone']} {says.get(z['rel'], z['rel'])} {z['service']}{names}: {' -> '.join(z['chain'])}; evidence {z['evidence']}")
    if holds:
        print("\n  In an account (not in the code: what a connected account holds on it; what a bucket holds was not read):")
        for h in holds:
            print(f"      {held_line(h)}: {' -> '.join(h['chain'])}; evidence {h['evidence']}")
    if runs:
        print("\n  Running on it, by a connected account or on the owner's word (not from the code; each line says whether")
        print("  a file in the code declares it too):")
        for x in runs:
            declared = "a deploy config in the code declares it too" if x["declared"] else "no file in the code declares it"
            if x["basis"] == "stated":
                print(f"      {x['repo']}: {', '.join(x['hosts'])}; {declared}; {x['evidence']}")
            else:
                also = f"; {x['by']} also said on {x['said_on']}: \"{x['text']}\"" if x["text"] else ""
                print(f"      {x['repo']}: project {x['app']}, {x['status']}; {declared}; evidence {x['evidence']}{also}")
    placed = ask(conn, WHAT_IF_REGIONS, p, ws)
    if placed:
        print(f"\n  Also running in a region of a cloud {org} operates, by the repository's own account")
        print("  (the provider's chain does not say so; the repository does):")
        for r in placed:
            how = "found by the agent, quote checked against the file" if r["confidence"] == "agent" else f"{r['confidence']} confidence"
            where = f" ({r['place']})" if r["place"] else ""
            print(f"      {r['repo']}: {r['service']} in {r['code']}{where}, {r['files']} files; {r['evidence']}: \"{r['text']}\"  [{how}]")
    near = ask(conn, OPEN_NEAR, p, ws)
    if near:
        print("\n  Not evidenced, on this answer's path (open questions; `python -m memory show <id>`):")
        dns: dict[str, list] = {}
        for d in ask(conn, DNS_NEAR, {"ids": [r["id"] for r in near[:12]]}):
            dns.setdefault(d["id"], []).append(d)
        for r in near[:12]:
            print(f"      {r['id']}: {r['text']}" + (f"  [searched {r['looks']}x, nothing found]" if r["looks"] else ""))
            if r.get("region_set") in SETTLES:
                print(f"          {SETTLES[r['region_set']]}")
            for d in dns.get(r["id"], []):
                print(f"          {dns_line(d)}")
        if any(r.get("region_set") in SETTLES for r in near[:12]):
            print("      (who decides where a service runs is our classification of the product, with no source recorded yet)")
        if len(near) > 12:
            print(f"      and {len(near) - 12} more")
    unknown = next(iter(ask(conn, UNKNOWN_SETTINGS, {"repo": repo}, ws)))
    if unknown["n"]:
        scope = f"in {repo} " if repo else "in this workspace " if ws else ""
        print(f"  {unknown['n']} setting{'s' if unknown['n'] != 1 else ''} {scope}with nobody evidenced behind, so possibly further paths: {', '.join(unknown['ids'])}{' …' if unknown['n'] > 8 else ''}")
    unread = not_read_on_path(conn, {(r["repo"], r["chain"][0]) for r in rows + deploys}, ws)
    if unread:
        print("\n  No account read, on this answer's path (for these the code is the only evidence; nobody has looked, which is not")
        print(f"  the same as nothing being there; `--only coverage`): {'; '.join(unread)}")
    aside = ask(conn, ASIDE, p, ws) + (ask(conn, ASIDE_CALLS, p, ws) if rows or ws else [])
    if aside:
        print("\n  Set aside, not counted here (benchmark, probe and spike scripts, recognised by their path):")
        for r in aside:
            one = r["files"] == 1
            how = f"call{'s' if one else ''} {r['callee']}" if r["callee"] else f"reach{'es' if one else ''} it"
            if r["callee"] and outside(ws, r["callee"]):
                how += f", crossing into {outside(ws, r['callee'])}"
            print(f"      {r['repo']}: {r['files']} script{'' if one else 's'} {how}, e.g. {r['example']}")
    if not rows and not across:
        return

    behind: dict[str, list[tuple[int, int]]] = {}
    for r in ask(conn, BEHIND, p, ws):
        behind.setdefault(r["repo"], []).append((r["hops"], r["files"]))
    if behind:
        print("\n  Behind those files, following imports (a file that imports one of them, and so on):")
        for name, steps in sorted(behind.items()):  # not `repo`: the queries below still need the argument
            total = sum(n for _, n in steps)
            spread = ", ".join(f"{n} at {h}" for h, n in steps)
            print(f"      {name}: {total} more files, by imports away: {spread}")

    if across:
        print("\n  Across repositories (a file names the address of an app that another repository deploys;")
        print("  the call reaches whatever that repository's code reaches, which request needs what is not modelled):")
        if any(r["onward"] for r in across):
            print("  (a call can lead on: where the app's own repository does not reach it, a file in that repository calls a further app)")
        for r in across:
            more = f"; {r['behind']} more files import them, up to {r['deepest']} imports away" if r["behind"] else ""
            crosses = f" [crosses into {outside(ws, r['callee'])}]" if outside(ws, r["callee"]) else ""
            print(f"      {r['caller']} -> {r['callee']}{crosses} ({', '.join(sorted(r['apps']))}): {r['files']} files ({', '.join(sorted(r['confidence']))} confidence){more}")
            if r["onward"]:
                way = " -> ".join(tagged(ws, name) for name in r["onward"])
                print(f"          {r['callee']} does not reach it itself; it calls on: {r['callee']} -> {way}, which does")
            print(f"          e.g. {r['example']}")
        for r in ask(conn, LONGEST, p, ws):
            print("\n  The longest chain, end to end:")
            for step in r["imports"][:-1]:
                print(f"      {r['caller']}/{step}  imports")
            crosses = f", crossing into {outside(ws, r['callee'])}" if outside(ws, r["callee"]) else ""
            print(f"      {r['caller']}/{r['imports'][-1]}  calls the app {r['app']}{crosses}  ({r['call_evidence']})")
            for file, app, evidence, into in zip(r["onward_files"], r["onward_apps"], r["onward_evidence"], r["onward_repos"]):
                crosses = f", crossing into {outside(ws, into)}" if outside(ws, into) else ""
                print(f"      {file}  calls the app {app}{crosses}  ({evidence})")
            print(f"      {r['reaches_from']}/{r['file']}  reaches {r['chain'][0]}  ({r['use_evidence']}, {r['via']})")
            print(f"      {' -> '.join(r['chain'])}")
            if r["onward_files"]:
                print("      (from one call to the next the link is the repository the app is deployed from, not a path through its code)")
    inbound = list(conn.execute(INBOUND, {**p, "repos": ws["repos"]})) if ws and rows else []
    if inbound:
        print("\n  Calling in from outside this workspace (an app deployed from here is named in their code; their files are not counted here):")
        for r in inbound:
            one = r["files"] == 1
            scripts = "" if not r["probes"] else " (a benchmark, probe or spike script)" if one else f" ({r['probes']} of them benchmark, probe or spike scripts)"
            print(f"      {tagged(ws, r['caller'])} -> {r['callee']}: {r['files']} file{'' if one else 's'}{scripts}, e.g. {r['example']}")


def not_read_on_path(conn, pairs: set[tuple[str, str]], ws: dict | None = None) -> list[str]:
    """Of the services the code names on an answer's path, those no account has been read for, most rested on first."""
    seen = connectors.coverage(conn)
    home = {repo: g for g in seen["workspaces"] for repo in g["repos"]}
    found: dict[str, dict[str, dict]] = {}
    for repo, service in pairs:
        entry = next((s for s in home[repo]["services"] if s["service"] == service), None) if repo in home else None
        if entry:
            found.setdefault(service, {})[home[repo]["label"]] = entry
    out = []
    for service, groups in sorted(found.items(), key=lambda kv: (-max(s["rests"]["files"] for s in kv[1].values()), kv[0])):
        unread = sorted(label for label, s in groups.items() if s["status"] in connectors.UNREAD)
        if not unread:
            continue
        k = next(iter(groups.values()))["connector"] or {}
        tag = "" if not seen["catalogue"] else " [no connector, decided against]" if k.get("state") == "declined" else \
            f" [connector {k['state']}]" if k else " [no connector]"
        where = "" if ws or len(unread) == len(groups) else f" for {', '.join(unread)}"
        out.append(f"{service}{where}{tag}")
    return out


def memory(conn, ws: dict | None = None) -> None:
    print("\n=== 3. What the memory holds: what is not known, what was found, and what is reused ==="
          + ("\n    (one memory for the whole store: this section is not split by workspace)" if ws else "") + "\n")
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
RETURN c.org AS org, s.name AS service, c.read AS read, c.by AS by, c.constructed AS constructed, apps, count(DISTINCT z) AS zones, count(DISTINCT h) AS hosts
ORDER BY service, org
"""
ZONES = "MATCH (z:Zone) RETURN z.name AS zone, z.mail AS mail, z.senders AS senders, z.issuers AS issuers ORDER BY zone"
HOSTS = """
MATCH (z:Zone)-[:HAS_HOST]->(h:Host)
OPTIONAL MATCH (h)-[p:POINTS_TO]->(t) OPTIONAL MATCH (a:Asset)-[:OBSERVED_AS]->(t) OPTIONAL MATCH (t)-[:BUILT_FROM]->(b:Repo)
OPTIONAL MATCH (h)-[st:STATED_AS]->(sr:Repo)
RETURN z.name AS zone, h.name AS host, h.proxied AS proxied, h.target AS target, labels(t)[0] AS kind, t.name AS leads_to,
       collect(DISTINCT a.repo) + collect(DISTINCT b.name) AS repos, p.basis AS basis, t.kind AS what,
       sr.name AS said_repo, st.text AS said_text, st.by AS said_by, st.on AS said_on, st.check AS said_check, st.note AS said_note
ORDER BY zone, host
"""
WHAT_IF_FRONTS = f"""
MATCH (repo:Repo)-[f:FRONTED_BY]->(s:Service)
MATCH p = (s)-{HOPS}->{{0,3}}(t:Service)-[:OPERATED_BY]->(o:Org)
WHERE (o.name = $org OR EXISTS {{ (o)-[own:ACQUIRED_BY WHERE {DATED.format(q='own')}]->{{1,3}}(:Org {{name: $org}}) }})
  AND ($repo IS NULL OR repo.name = $repo)
RETURN repo.name AS repo, f.host AS host, f.mode AS mode, f.app AS app, f.evidence AS evidence, [n IN nodes(p) | n.name] AS chain,
       f.basis AS basis, f.stated_text AS text, f.stated_by AS by, f.stated_on AS said_on
ORDER BY repo, host
"""
# What a DNS zone names, one row per kind and service: who receives its mail, who may send it, who may issue its
# certificates (an account read of the zone), and the registry of the zone's own ending. A zone belongs to a
# workspace, not to a repository, and none of this is in the code, so it never adds to a file count either.
ZONE_RELS = "RECEIVES_MAIL_AT|SENDS_MAIL_VIA|CERTIFICATES_FROM|NAMED_UNDER"
WHAT_IF_ZONES = f"""
MATCH (z:Zone)-[zn:{ZONE_RELS}]->(s:Service)
MATCH p = (s)-{HOPS}->{{0,3}}(t:Service)-[b:OPERATED_BY]->(o:Org)
WHERE (o.name = $org OR EXISTS {{ (o)-[own:ACQUIRED_BY WHERE {DATED.format(q='own')}]->{{1,3}}(:Org {{name: $org}}) }})
OPTIONAL MATCH (c:Account)-[:HOLDS]->(z)
RETURN z.name AS zone, type(zn) AS rel, s.name AS service, zn.names AS names, zn.read AS read, coalesce(zn.evidence, zn.source) AS evidence,
       c.key AS account, [n IN nodes(p) | n.name] AS chain, [r IN relationships(p) | type(r)] AS rels,
       [r IN relationships(p) | r.source] AS sources, [r IN relationships(p) | r.as_of] AS dates, [r IN relationships(p) | r.note] AS notes, b.role AS role
ORDER BY zone, rel, service, size(chain)
"""

# What a connected account holds on a service the organisation operates (an AWS read: a bucket, an inference profile),
# one row per thing held and chain. None of it is in the code. A thing held that the read joins to a repository's use
# carries that repository and the regions its code names; one no file names carries none. Where it is: each region
# it is stored in (STORES_IN) or may run in (RUNS_IN), with the region's place.
WHAT_IF_HELD = f"""
MATCH (c:Account)-[:RUNS]->(d:Deployment)-[:OF]->(s:Service)
MATCH p = (s)-{HOPS}->{{0,3}}(t:Service)-[b:OPERATED_BY]->(o:Org)
WHERE (o.name = $org OR EXISTS {{ (o)-[own:ACQUIRED_BY WHERE {DATED.format(q='own')}]->{{1,3}}(:Org {{name: $org}}) }})
OPTIONAL MATCH (a:Asset)-[:OBSERVED_AS]->(d) OPTIONAL MATCH (a)-[:IN]->(ag:Region)
WITH c, d, s, p, b, collect(DISTINCT a.repo) AS repos, collect(DISTINCT ag.code) AS asked
OPTIONAL MATCH (d)-[i:RUNS_IN|STORES_IN]->(g:Region) OPTIONAL MATCH (g)-[:AT]->(pl:Place)
WITH c, d, s, p, b, repos, asked, collect(DISTINCT [g.code, pl.name, type(i)]) AS regions
RETURN c.key AS account, c.service AS provider, c.org AS org, c.read AS read, c.constructed AS constructed,
       d.name AS name, d.kind AS kind, d.model AS model, d.region AS region, d.evidence AS evidence, s.name AS service,
       repos, asked, [r IN regions WHERE r[0] IS NOT NULL] AS regions,
       [n IN nodes(p) | n.name] AS chain, [r IN relationships(p) | type(r)] AS rels,
       [r IN relationships(p) | r.source] AS sources, [r IN relationships(p) | r.as_of] AS dates, [r IN relationships(p) | r.note] AS notes, b.role AS role
ORDER BY account, kind, name, size(chain)
"""


def held(conn, org: str, as_of: str, ws: dict | None = None, repo: str | None = None) -> list[dict]:
    """What a connected account holds on a service `org` operates, once per thing held, by its shortest chain.
    For a workspace, only its own accounts; for one repository, only what the read joins to that repository."""
    keys = {a["key"] for a in ws["accounts"]} if ws else None
    out, seen = [], set()
    for h in conn.execute(WHAT_IF_HELD, {"org": org, "as_of": as_of}):
        h = dict(h)
        if (keys is not None and h["account"] not in keys) or (repo and repo not in h["repos"]) or (h["account"], h["name"], h["kind"]) in seen:
            continue
        seen.add((h["account"], h["name"], h["kind"]))
        out.append({**h, "regions": sorted(h["regions"], key=lambda r: r[0])})
    return out


def held_line(h: dict) -> str:
    """One line for a thing an account holds: what it is, where, and what the code says of it."""
    where = ", ".join(f"{code} ({place})" if place else code for code, place, _ in h["regions"]) or "no region listed"
    what, said = {"bucket": ("an S3 bucket", "stored in " + where),
                  "inference profile": (f"an Amazon Bedrock inference profile ({h['model'] or 'model not listed'})",
                                        "a request to it may be served in " + where)}.get(h["kind"], (f"a {h['kind'] or 'resource'}", "in " + where))
    code = f"the code of {', '.join(h['repos'])} names {', '.join(h['asked']) or 'no region'}" if h["repos"] else "no file in the scanned code names it"
    return f"{h['name']}, {what} in the {h['provider']} account {h['org']}: {said}; {code}"


# Not from the code: an account shows a project built from the repository, or the owner says its domain is that repository.
WHAT_IF_RUNS = f"""
MATCH (repo:Repo)-[x:RUNS_ON]->(s:Service)
MATCH p = (s)-{HOPS}->{{0,3}}(t:Service)-[:OPERATED_BY]->(o:Org)
WHERE (o.name = $org OR EXISTS {{ (o)-[own:ACQUIRED_BY WHERE {DATED.format(q='own')}]->{{1,3}}(:Org {{name: $org}}) }})
  AND ($repo IS NULL OR repo.name = $repo)
RETURN DISTINCT repo.name AS repo, x.app AS app, x.basis AS basis, x.status AS status, x.hosts AS hosts, x.evidence AS evidence,
       x.stated_text AS text, x.stated_by AS by, x.stated_on AS said_on, EXISTS {{ (repo)-[:DEPLOYS_TO]->(s) }} AS declared
ORDER BY repo, basis
"""
OBSERVED = """
MATCH (c:Account)-[:RUNS]->(d:Deployment)
OPTIONAL MATCH (d)-[i:RUNS_IN]->(g:Region)
WITH c, d, collect(g.code) AS codes, collect(i.machines) AS counts, collect(i.started) AS up
OPTIONAL MATCH (a:Asset)-[:OBSERVED_AS]->(d) OPTIONAL MATCH (a)-[:IN]->(dg:Region)
WITH c, d, codes, counts, up, collect(DISTINCT a.repo) AS repos, collect(DISTINCT dg.code) AS declared
OPTIONAL MATCH (d)-[:BUILT_FROM]->(r:Repo) OPTIONAL MATCH (d)-[:STORES_IN]->(sg:Region) OPTIONAL MATCH (sg)-[:AT]->(sp:Place)
RETURN c.org AS org, d.name AS app, sg.code AS stored, sp.name AS stored_at, d.region AS asked, d.model AS model, d.status AS status, d.machines AS machines, d.started AS started, codes, counts, up,
       repos, declared, d.built_from AS built_from, d.commit AS commit, r.commit AS scanned, d.last_release AS released,
       d.read AS read, size(d.secret_names) AS secrets, d.kind AS kind, c.service AS service, r.name AS built_repo,
       d.default_region AS default_region, d.source AS source, d.dirty AS dirty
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
MATCH (a:Asset)-[:OBSERVED_AS]->(d:Deployment) WHERE NOT coalesce(d.kind, '') IN ['inference profile', 'bucket']
WITH a.repo AS repo, collect(DISTINCT d) AS apps
MATCH (:Repo {name: repo})-[:HAS]->(:Feature)<-[:PART_OF]-(f:File)-[u:USES]->(s:Service)
WHERE u.via STARTS WITH 'env ' AND NOT f.test AND NOT f.probe
WITH repo, apps, s, substring(u.via, 4) AS name, count(DISTINCT f) AS files
RETURN repo, s.name AS service, s.kind AS kind, name, files,
       [d IN apps WHERE name IN d.secret_names OR name IN d.env_names | d.name] AS set_in,
       [d IN apps | d.name] AS apps, reduce(all = [], d IN apps | all + d.secret_names) AS secrets
ORDER BY repo, service, name
"""


# ---- one workspace

def _narrow(cypher: str, place: str, becomes: str) -> str:
    """A query for one workspace: one place in it is rewritten. Fails if that place has gone from the query."""
    if cypher.count(place) != 1:
        raise ValueError(f"cannot narrow a query to a workspace: it should contain {place!r} once")
    return cypher.replace(place, becomes)


def _also(cypher: str, place: str, condition: str) -> str:
    return _narrow(cypher, place, f"{place} AND {condition}")


_REPO, _FILE, _CALLER = "($repo IS NULL OR repo.name = $repo)", "($repo IS NULL OR f.repo = $repo)", "NOT c.test AND NOT c.probe"
# The same questions asked of one workspace ($repos, $accounts, $zones). The queries above stay as they are,
# so a run without --workspace, and blast.py which borrows them, ask exactly what they asked before.
# Only files in the workspace's repositories are counted. A call is followed wherever it leads: the file
# that calls must be in the workspace, the app it calls need not be, and the answer says when it is not.
IN_WORKSPACE = {
    EXPOSURE: _also(EXPOSURE, "NOT o.incorporated_in IN $inside", "repo.name IN $repos"),
    EXPOSURE_DEPLOYS: _also(EXPOSURE_DEPLOYS, "NOT o.incorporated_in IN $inside", "repo.name IN $repos"),
    WHAT_IF: _also(WHAT_IF, _REPO, "repo.name IN $repos"),
    WHAT_IF_FILES: _also(WHAT_IF_FILES, _REPO, "repo.name IN $repos"),
    WHAT_IF_DEPLOYS: _also(WHAT_IF_DEPLOYS, _REPO, "repo.name IN $repos"),
    WHAT_IF_FRONTS: _also(WHAT_IF_FRONTS, _REPO, "repo.name IN $repos"),
    WHAT_IF_RUNS: _also(WHAT_IF_RUNS, _REPO, "repo.name IN $repos"),
    WHAT_IF_REGIONS: _also(WHAT_IF_REGIONS, _REPO, "repo.name IN $repos"),
    OPEN_NEAR: _narrow(_also(_also(OPEN_NEAR, "($repo IS NULL OR q.repo IS NULL OR q.repo = $repo)", "(q.repo IS NULL OR q.repo IN $repos)"),
                             "($repo IS NULL OR EXISTS { (:File {repo: $repo})-[:USES]->(t) })",
                             "EXISTS { (wf:File)-[:USES]->(t) WHERE wf.repo IN $repos }"),
                       "(t:Asset AND", "(t:Asset AND t.repo IN $repos AND"),
    UNKNOWN_SETTINGS: _narrow(UNKNOWN_SETTINGS, "WHERE $repo IS NULL OR q.repo = $repo", "WHERE ($repo IS NULL OR q.repo = $repo) AND q.repo IN $repos"),
    BEHIND: _also(BEHIND, _FILE, "f.repo IN $repos"),
    ACROSS: _also(ACROSS, _CALLER, "c.repo IN $repos"),
    LONGEST: _also(LONGEST, _CALLER, "c.repo IN $repos"),
    ASIDE: _also(ASIDE, _FILE, "f.repo IN $repos"),
    ASIDE_CALLS: _narrow(ASIDE_CALLS, "(:Repo {name: callee})", "(:Repo {name: callee}) WHERE c.repo IN $repos"),
    ACCOUNTS: _narrow(ACCOUNTS, "(c)-[:HOLDS]->(z:Zone)", "(c)-[:HOLDS]->(z:Zone) WHERE z.name IN $zones"),
    OBSERVED: _narrow(OBSERVED, "(c:Account)-[:RUNS]->(d:Deployment)", "(c:Account)-[:RUNS]->(d:Deployment) WHERE c.key IN $accounts"),
    NOT_FOUND: _also(NOT_FOUND, "WHERE NOT EXISTS { (a)-[:OBSERVED_AS]->(:Deployment) }", "c.key IN $accounts AND a.repo IN $repos"),
}

# The other direction, asked only of a workspace: files outside it that call an app one of its repositories
# deploys, where that repository reaches $org. They would be hit too; they are another workspace's files.
INBOUND = _also(DIRECT, _FILE, "f.repo IN $repos") + """
UNWIND direct AS f WITH DISTINCT f.repo AS callee
MATCH (c:File)-[call:CALLS]->(:Repo {name: callee}) WHERE NOT c.test AND NOT c.repo IN $repos
RETURN c.repo AS caller, callee, count(DISTINCT c) AS files, count(DISTINCT CASE WHEN c.probe THEN c END) AS probes,
       min(call.evidence) AS example
ORDER BY caller, callee
"""


def scope(conn, key: str) -> dict:
    """One workspace as the queries need it: what it holds, and the workspace of every other repository."""
    seen = workspaces.overview(conn)
    chosen = next((w for w in seen["workspaces"] if w["key"] == key), None)
    if chosen is None:
        known = ", ".join(w["key"] for w in seen["workspaces"]) or "none; scan again, or: uv run python -m workspaces --store <store>"
        raise SystemExit(f"no workspace '{key}' in this store (workspaces: {known})")
    shown = {w["key"]: w["label"] for w in seen["workspaces"]}
    return {**chosen, "account_keys": [a["key"] for a in chosen["accounts"]],
            "home": {name: shown[k] for name, k in seen["of"]["Repo"].items()}}


def ask(conn, cypher: str, params: dict | None = None, ws: dict | None = None) -> list:
    """Run a query as it stands, or, when a workspace is chosen, its form narrowed to that workspace."""
    if ws is None:
        return list(conn.execute(cypher, params) if params is not None else conn.execute(cypher))
    return list(conn.execute(IN_WORKSPACE[cypher], {**(params or {}), "repos": ws["repos"], "accounts": ws["account_keys"], "zones": ws["zones"]}))


def outside(ws: dict | None, repo: str) -> str | None:
    """Where a repository is, when it is not in the chosen workspace: the other workspace by name. None when it is inside."""
    if ws is None or repo in ws["repos"]:
        return None
    return f"the workspace {ws['home'][repo]}" if repo in ws["home"] else "a repository no workspace holds"


def tagged(ws: dict | None, repo: str) -> str:
    return f"{repo} [in {outside(ws, repo)}]" if outside(ws, repo) else repo


def accounts_read(conn, ws: dict | None = None) -> list[dict]:
    """The accounts read. For one workspace: those it holds whole, and those it holds a zone of, counted by those zones only."""
    if ws is None:
        return [{**dict(c), "whole": True} for c in conn.execute(ACCOUNTS)]
    held = {(a["service"], a["org"]) for a in ws["accounts"]}
    return [{**dict(c), "whole": (c["service"], c["org"]) in held, "apps": c["apps"] if (c["service"], c["org"]) in held else 0}
            for c in ask(conn, ACCOUNTS, None, ws) if (c["service"], c["org"]) in held or c["zones"]]


def observed(d) -> str:
    """One line for what an account showed of an app."""
    if d["kind"] == "pages":
        return f"a Pages project, {d['status']}"
    if d["kind"] == "inference profile":
        return (f"an Amazon Bedrock inference profile ({d['model'] or 'model not listed'}), {d['status']}; asked in {d['asked']}, "
                f"it may serve a request in {', '.join(sorted(d['codes'])) or 'no region listed'}")
    if d["kind"] == "bucket":
        return f"an S3 bucket, stored in {d['stored']}" + (f" ({d['stored_at']})" if d["stored_at"] else "")
    if d["kind"] == "project":
        where = f", in {', '.join(sorted(d['codes']))}" if d["codes"] else ""
        return f"a {d['service']} project, {d['status']}; latest production deployment {d['released'] or 'not on record'}{where}"
    if not d["machines"]:
        up = "no machines"
    else:
        where = ", ".join(f"{code} x{n}" for code, n in zip(d["codes"], d["counts"]))
        up = f"{d['started']} of {d['machines']} machine{'' if d['machines'] == 1 else 's'} started, in {where}"
    return f"{d['status']}, {up}; last release {d['released'] or 'not on record'}"


def stated(a) -> str:
    return f"{a['stated']}, {a['by']} said on {a['said_on']}: \"{a['text']}\""


def account(conn, ws: dict | None = None) -> None:
    print("\n=== 4. What the account shows, beside what the code declares" + (f" (workspace {ws['label']})" if ws else "") + " ===")
    accounts = accounts_read(conn, ws)
    if not accounts:
        print("    no account or zone is connected to this workspace" if ws else "    no account has been read (uv run python -m account fly <organisation>)")
        return
    print("    (read-only listings; setting names only, never values; started machines are counted at the moment of the read,")
    print("     and an app set to start on demand can show none)")
    print("    A setting baked into an image at build time is not in the account, so 'set in none' can also mean that.")
    for c in accounts:
        holds = f"{c['zones']} zones, {c['hosts']} hostnames" + (f", {c['apps']} Pages projects" if c["apps"] else "") if c["zones"] else f"{c['apps']} {'projects' if c['service'] == 'Vercel' else 'apps'}"
        part = "" if c["whole"] else "; of this account, only the zones this workspace holds"
        if c["service"] == "AWS":
            holds = f"{c['apps']} {'resource' if c['apps'] == 1 else 'resources'} kept (buckets and inference profiles)"
        kind = "account" if c["zones"] or c["service"] == "AWS" else "team" if c["service"] == "Vercel" else "organisation"
        print(f"    {c['service']} {kind} {c['org']}: {holds}, {c['by']}, {'written' if c['constructed'] else 'read'} {c['read']}{part}")
    rows = ask(conn, OBSERVED, None, ws)
    print("\n  Running, and declared by a scanned repository:")
    for d in (d for d in rows if d["repos"]):
        print(f"      {d['app']} ({', '.join(tagged(ws, r) for r in d['repos'])}): {observed(d)}")
        project = d["kind"] == "project"
        built = "its latest production deployment was built" if project else "the running image was built"
        if d["kind"] == "inference profile" and sorted(d["codes"]) != sorted(d["declared"]):
            print(f"          differs: the code calls Bedrock in {', '.join(d['declared']) or 'no region'}; through the profile a request "
                  f"may be served in {', '.join(sorted(d['codes']))}")
        elif d["codes"] and sorted(d["codes"]) != sorted(d["declared"]):
            runs_in = "its latest production deployment ran in" if project else "machines run in"
            print(f"          differs: the deploy config names {', '.join(d['declared']) or 'no region'}; {runs_in} {', '.join(sorted(d['codes']))}")
        if project and d["default_region"] and d["codes"] and d["default_region"] not in d["codes"]:
            print(f"          the project's own default region is {d['default_region']}; its latest production deployment ran in {', '.join(sorted(d['codes']))}")
        if project and (d["source"] == "cli" or d["dirty"]):
            print("          that deployment was " + " and ".join(x for x in ("sent from the command line, not built from a push" if d["source"] == "cli" else "",
                                                                             "made from a folder with uncommitted changes" if d["dirty"] else "") if x))
        if d["commit"] and d["scanned"] and d["commit"] != d["scanned"]:
            print(f"          differs: {built} from commit {d['commit']} of {d['built_from']}; the scan read {d['scanned']}")
        elif d["commit"] and d["scanned"]:
            print(f"          {built} from the commit the scan read ({d['commit']})")
        elif d["machines"] and not d["commit"]:
            print("          the image carries no label naming the repository or commit it was built from")
    by_account = [d for d in rows if not d["repos"] and d["built_repo"]]
    if by_account:
        print("\n  Running, built from a scanned repository, and declared by no file in its code (the account is the evidence):")
        for d in by_account:
            print(f"      {d['app']} ({tagged(ws, d['built_repo'])}): {observed(d)}")
            if d["commit"] and d["scanned"] and d["commit"] != d["scanned"]:
                print(f"          differs: it was built from commit {d['commit']} of {d['built_from']}; the scan read {d['scanned']}")
            elif d["commit"] and d["scanned"]:
                print(f"          built from the commit the scan read ({d['commit']})")
    held = [d for d in rows if not d["repos"] and not d["built_repo"] and d["kind"] in ("bucket", "inference profile")]
    if held:
        print("\n  Held in an account, and named by no file in the scanned code (what it holds was not read):")
        for d in held:
            print(f"      {d['app']} ({d['service']} {d['org']}): {observed(d)}")
    undeclared = [d for d in rows if not d["repos"] and not d["built_repo"] and d not in held]
    if undeclared:
        print("\n  Running, and declared by no scanned repository (so nothing in the graph says what it reaches):")
        for d in undeclared:
            built = f"; image built from {d['built_from']}" if d["built_from"] else ""
            print(f"      {d['app']} ({d['org']}): {observed(d)}; {d['secrets']} secret name{'' if d['secrets'] == 1 else 's'} set{built}")
    missing = ask(conn, NOT_FOUND, None, ws)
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
    hostnames(conn, ws)
    by_repo: dict[str, list] = {}
    for r in conn.execute(SETTINGS):
        if ws is None or r["repo"] in ws["repos"]:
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


def hostnames(conn, ws: dict | None = None) -> None:
    hosts = [h for h in conn.execute(HOSTS) if ws is None or h["zone"] in ws["zones"]]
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
            issuers = f"; may issue its certificates: {', '.join(z['issuers'])}" if z.get("issuers") else ""
            said = next((workspaces.stated(x) for x in (ws or {}).get("held", []) if x["kind"] == "Zone" and x["id"] == zone and workspaces.stated(x)), None)
            print(f"      {zone}{mail}{senders}{issuers}" + (f"; in this workspace on a statement, not a read: {said}" if said else ""))
        how = "proxied through it" if h["proxied"] else "DNS only"
        if h["kind"] == "Deployment":
            repos = [tagged(ws, r) for r in sorted(set(h["repos"]))]
            leads = f"the {'project' if h['what'] == 'project' else 'app'} {h['leads_to']}" + (f" ({', '.join(repos)})" if repos else " (no scanned repository)") + f", because {h['basis']}"
        elif h["kind"] == "Service":
            leads = f"{h['leads_to']}, because {h['basis']}"
        else:
            leads = (f"{h['target']}, " if h["target"] else "an address, ") + "which nothing read so far explains"
        print(f"          {h['host']}: {how} -> {leads}")
        if h["said_repo"]:
            print(f"              stated, not read: {h['said_by']} said on {h['said_on']}: \"{h['said_text']}\" ({tagged(ws, h['said_repo'])}); "
                  + h["said_check"] + (f": {h['said_note']}" if h["said_check"] == "a read differs" else ""))


def _lines(held: list[dict]) -> str:
    """Where workspaces.toml says so: the line, or the run of lines, behind a list of things a workspace holds."""
    numbers = sorted(int(h["evidence"].rsplit(":", 1)[1]) for h in held if ":" in h["evidence"])
    name = held[0]["evidence"].split(":")[0]
    if len(numbers) != len(held):
        return name
    return f"{name}:{numbers[0]}" if numbers[0] == numbers[-1] else f"{name}:{numbers[0]}-{numbers[-1]}"


def workspaces_section(conn) -> None:
    print("\n=== 5. Workspaces: what is read together, what is in none, and what crosses between them ===")
    seen = workspaces.overview(conn)
    if not seen["workspaces"]:
        print("    no workspaces in this store (scan again, or: uv run python -m workspaces --store <store>)")
        return
    print("    (from workspaces.toml, with the lines that say so; a thing is in at most one workspace;")
    print("     what is known about providers is shared by all of them)\n")
    shown = {w["key"]: w["label"] for w in seen["workspaces"]}
    accounts = {a["key"]: f"{a['service']} {a['org']}" for w in seen["workspaces"] for a in w["accounts"]}
    for w in seen["workspaces"]:
        print(f"  {w['label']}  (--workspace {w['key']})")
        for kind, word, names in (("Repo", "repositories", w["repos"]), ("Account", "accounts", [a["key"] for a in w["accounts"]]), ("Zone", "zones", w["zones"])):
            held = [h for h in w["held"] if h["kind"] == kind]
            if names:
                print(f"      {word} ({len(names)}): {', '.join(accounts.get(n, n) if kind == 'Account' else n for n in names)}  [{_lines(held)}]")
            elif kind == "Repo" and w["patterns"]:
                print(f"      repositories (0): none in this store; it claims every directory scanned from {', '.join(w['patterns'])}")
            else:
                print(f"      {word}: none" + (" connected" if kind == "Account" else ""))
        for h in w["held"]:
            if workspaces.stated(h):
                what = accounts.get(h["id"], h["id"]) if h["kind"] == "Account" else h["id"]
                print(f"          {what}: a statement, not a read; {workspaces.stated(h)}")
        for kind, text in (("missing", "named in workspaces.toml, not in this store"), ("not_scanned", "matched by its pattern, not scanned into this store"),
                           ("conflicts", "claimed twice")):
            if w[kind]:
                print(f"      {text}: {', '.join(w[kind])}")
    print("\n  In no workspace (in the store, claimed by none):")
    u = seen["unassigned"]
    held_in = {s["key"]: f"{s['service']} account {s['org']}" for s in seen["split"]}
    loose = ([f"repository {r}" for r in u["repos"]] + [f"account {a['service']} {a['org']}" for a in u["accounts"]]
             + [f"zone {z['name']}" + (f", held in the {held_in[z['account']]}" if z["account"] in held_in else "") for z in u["zones"]])
    for line in loose or ["nothing"]:
        print(f"      {line}")
    if seen["split"]:
        print("\n  Accounts held zone by zone, not as a whole:")
        for s in seen["split"]:
            print(f"      {s['service']} {s['org']}: " + "; ".join(f"{z['name']} in {shown[z['workspace']] if z['workspace'] else 'no workspace'}" for z in s["zones"]))
    print("\n  Calls that cross between workspaces (a file in one names the address of an app that a repository in another deploys):")
    if not seen["crossings"]:
        print("      none")
    for c in seen["crossings"]:
        ends = " -> ".join(shown[k] if k else "no workspace" for k in (c["from"], c["to"]))
        print(f"      {ends}: {c['caller']}/{c['file']} calls the app {c['app']} of {c['callee']}")
        print(f"          evidence {c['evidence']}  ({c['via']})  because  {c['basis']}  [{c['confidence']} confidence]")
        if c["probe"] or c["test"]:
            print(f"          a {'test' if c['test'] else 'benchmark, probe or spike script'}: set aside in the what-if counts, and listed there as set aside")


def _n(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def _rests(r: dict, names: bool = True) -> str:
    """What rests on a service, in one line. Without `names`, declared deployments are counted and not listed again."""
    parts = []
    if r["calling"]:
        parts.append(f"{_n(r['calling'], 'file calls', 'files call')} it")
    if r["fetching"]:
        parts.append(f"{_n(r['fetching'], 'file only fetches', 'files only fetch')} from it (models, data)")
    if not r["calling"] and not r["fetching"]:
        parts.append("no file calls it")
    if r["behind"]:
        parts.append(f"{r['behind']} more behind {'it' if r['calling'] + r['fetching'] == 1 else 'them'} through imports")
    line = ", ".join(parts)
    if r["repos"]:
        line += f"; {_n(len(r['repos']), 'repository', 'repositories')} ({', '.join(r['repos'])})"
    if r["deployments"]:
        line += f"; {_n(len(r['deployments']), 'declared deployment')}" + (f": {', '.join(r['deployments'])}" if names else "")
    if r["set_aside"]:
        line += f"; {_n(r['set_aside'], 'test or probe file')} set aside"
    return line


def _read(s: dict) -> str:
    """The date and scope of the reads that count for a service."""
    out = []
    for a in s["accounts"]:
        unit = "account" if a["zones"] else "team" if s["service"] == "Vercel" else "organisation"
        holds = f"zone{'s' if len(a['zones']) != 1 else ''} {', '.join(a['zones'])}" if a["zones"] else \
            _n(len(a["apps"]), "project" if unit == "team" else "app")
        loose = "" if a["held"] else "; held by no workspace"
        out.append(f"{unit} {a['org']} ({holds}), {a['by']}, written {a['read']}{loose}" if a.get("constructed") else
                   f"{unit} {a['org']} ({holds}), read {a['read']} by {a['by']}{loose}")
    return "; ".join(out)


def _seen(s: dict, only_undeclared: bool = False) -> list[str]:
    """What an account or a statement shows of a service that is not from the code."""
    lines = []
    fronts = [x for x in s["seen"] if x["edge"] == "FRONTED_BY"]
    if fronts and not only_undeclared:
        repos = sorted({x["repo"] for x in fronts})
        said = next((x for x in fronts if x["stated_text"]), None)
        how = "on a statement, not a read" if all(x["basis"] == "stated" for x in fronts) else f"an account read of {max(x['read'] for x in fronts)}"
        also = f"; {said['stated_by']} {'said' if how.startswith('on') else 'also said'} on {said['stated_on']}: \"{said['stated_text']}\"" if said else ""
        lines.append(f"in front of {_n(len(repos), 'repository', 'repositories')} ({', '.join(repos)}) by {_n(len(fronts), 'hostname')} "
                     f"({', '.join(x['host'] for x in fronts)}); {how}{also}")
    for x in (x for x in s["seen"] if x["edge"] == "RUNS_ON" and not (only_undeclared and x["declared"])):
        what = f"the project {x['app']}, {x['status']}" if x["app"] else f"its domain{'s' if len(x['hosts'] or []) != 1 else ''} {', '.join(x['hosts'] or [])}"
        how = "on a statement, not a read" if x["basis"] == "stated" else f"an account read of {x['read']}"
        also = f"; {x['stated_by']} {'said' if x['basis'] == 'stated' else 'also said'} on {x['stated_on']}: \"{x['stated_text']}\"" if x["stated_text"] else ""
        declared = "a deploy config in the code declares it too" if x["declared"] else "no file in the code declares it"
        lines.append(f"under {x['repo']}: {what}; {declared}; {how}{also}")
    return lines


def coverage_section(conn, ws: dict | None = None) -> None:
    print("\n=== 6. Coverage: where an account has been read, and where nobody has looked ===")
    seen = connectors.coverage(conn)
    print("    (per workspace, for every hosted service its code names or an account shows; worked out from the store each time,")
    print("     not stored. A read lists only what was named, so \"read\" never means a whole account was seen.")
    print("     Not read means nobody has looked. It does not mean nothing is there.)")
    print("    \"Found\" is matched on declared deployments only: no read is matched against a single file that calls a provider.")
    print("    The unread services are numbered by how much rests on each; the number is a service's place among all the unread")
    print("    services of its workspace, whatever heading it is under. That numbered list is \"suggested by your code\".")
    first, rest = seen["order"].split("; ", 1)
    print(f"    The order: {first};\n     {rest}.")
    if not seen["catalogue"]:
        print("    This store holds no connector catalogue, so whether a connector exists is not known here")
        print("    (scan again, or: uv run python -m connectors --store <store>).")
    headings = dict(seen["headings"])
    if not seen["catalogue"]:
        headings["not_read_none"] = "Not read (whether a connector exists is not in this store)"
    notes = {"read": "an account was read, and every deployment the code declares on it was found",
             "read_in_part": "an account was read, and a deployment the code declares was not in it",
             "not_read_built": "a read can be made today; none has been made for this workspace",
             "not_read_planned": "nothing can be read yet",
             "not_read_none": "for these the code is the only evidence there can be for now",
             "seen_only": "no file and no deploy config here names it; the opposite gap"}
    groups = [g for g in seen["workspaces"] if ws is None or g["key"] == ws["key"]]
    for g in sorted(groups, key=lambda g: not g["ranked"]):  # the ranked ones first; a constructed example after them
        services = g["services"]
        at = f"  (--workspace {g['key']})" if g["key"] else ""
        print(f"\n  {g['label']}{at}: {_n(len(g['repos']), 'repository', 'repositories')}, {_n(len(services), 'hosted service')} reached")
        if g["constructed"]:
            print("      a constructed example: it has no accounts by design, so everything its code names is unread.")
            print("      Listed, not numbered, and not among the suggestions.")
        elif g["key"] is None:
            print("      repositories no workspace holds: no account can be held for them, so they are listed and not numbered.")
        if not g["repos"]:
            print("      no repository of it is in this store")
        for status, heading in headings.items():
            here = [s for s in services if s["status"] == status]
            if not here:
                continue
            print(f"\n    {heading} ({notes[status]}):")
            for s in here:
                k = s["connector"] or {}
                if status in ("read", "read_in_part"):
                    print(f"      {s['service']}: {_read(s)}")
                    if k.get("scope"):
                        print(f"          what a read covers: {k['scope']}")
                    found = [d for d in s["declared"] if d["found"]]
                    if s["declared"]:
                        print(f"          declared by the code and found: {len(found)} of {len(s['declared'])}" + (f" ({', '.join(d['app'] + ' in ' + d['repo'] for d in found)})" if found else ""))
                    else:
                        print("          the code declares no deployment on it, so there was nothing to match")
                    absent: dict[str, list[str]] = {}  # one line per statement, and one for those nobody has spoken about
                    for d in (d for d in s["declared"] if not d["found"]):
                        said = f"{stated({**d, 'by': d['stated_by'], 'said_on': d['stated_on'], 'text': d['stated_text']})}  [a statement, not a read]" if d["stated"] else \
                            "it may run somewhere that was not read, or not at all"
                        absent.setdefault(said, []).append(f"{d['app']} ({d['repo']})")
                    for said, apps in absent.items():
                        print(f"          declared and not in what was read: {', '.join(apps)}; {said}")
                    undeclared = [name for a in s["accounts"] for name in a["undeclared"]]
                    if undeclared:
                        print(f"          in the account, declared by no scanned repository: {', '.join(undeclared)}")
                    for line in _seen(s, only_undeclared=True):
                        print(f"          the account also shows, {line}")
                    print(f"          rests on it: {_rests(s['rests'], names=False)}")
                elif status == "seen_only":
                    print(f"      {s['service']}: {_read(s) or 'no account read'}")
                    for line in _seen(s):
                        print(f"          {line}")
                    if s["rests"]["set_aside"]:
                        print(f"          {_n(s['rests']['set_aside'], 'test or probe file names', 'test or probe files name')} it: set aside, and counted nowhere")
                else:
                    number = f"{s['rank']}. " if s["rank"] else ""
                    print(f"      {number}{s['service']}: {_rests(s['rests'])}")
                    pad = " " * (10 + (len(number) if number else 0))
                    others: dict[str, list[dict]] = {}
                    for a in s["elsewhere"]:
                        others.setdefault(f"for {a['workspace']}" if a["workspace"] else "and is held by no workspace", []).append(a)
                    for whose, read in others.items():
                        print(f"{pad}{s['service']} has been read {whose} ({', '.join(a['org'] for a in read)}; {max(a['read'] for a in read)}): "
                              "that read does not cover this workspace")
                    if k.get("state") == "built":
                        print(f"{pad}a read shows: {k['shows']}  [{k['module']}]")
                        print(f"{pad}what a read covers: {k['scope']}")
                    elif k.get("state") == "planned":
                        print(f"{pad}connector {k['name']}, planned and not built; a read is intended to show: {k['shows']}  [{k['evidence']}]")
                    elif k.get("state") == "declined":
                        print(f"{pad}decided against a connector ({k['name']}); {k['stated_by']} said on {k['stated_on']}: \"{k['stated_text']}\"  [a statement; {k['evidence']}]")
    if seen["catalogue"]:
        print("\n  The connectors (connectors.toml):")
        for state, word in connectors.STATES.items():
            names = [k["name"] + ("" if k["reads"] else " (tied to no service in the seed)") + (f" (not in this store: {', '.join(k['missing'])})" if k["missing"] else "")
                     for k in seen["connectors"] if k["state"] == state]
            print(f"      {word}: {', '.join(names) or 'none'}")
        print("      every other hosted service has no connector: a fact about this tool, not about the provider")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--store", default="stack.rl")
    ap.add_argument("--org", action="append", help="organisation for query 2 (repeatable; default Amazon)")
    ap.add_argument("--as-of", default=date.today().isoformat(), metavar="YYYY-MM-DD",
                    help="follow ownership as it stood on this date (default: today)")
    ap.add_argument("--repo", help="answer query 2 for one repository only")
    ap.add_argument("--workspace", metavar="KEY", help="count only what one workspace holds (the keys: --only workspaces); "
                    "a call that leaves the workspace is kept and named as a crossing")
    ap.add_argument("--only", choices=("exposure", "what-if", "memory", "account", "workspaces", "coverage"), help="run one query")
    args = ap.parse_args()
    conn = relate.connect(args.store, read_only=True)
    ws = scope(conn, args.workspace) if args.workspace else None
    if ws and args.repo and args.repo not in ws["repos"]:
        raise SystemExit(f"{args.repo} is not in the workspace {ws['label']}" + (f"; it is in {outside(ws, args.repo)}" if args.repo in ws["home"] else ""))
    if args.only in (None, "exposure"):
        exposure(conn, args.as_of, ws)
    if args.only in (None, "what-if"):
        for org in args.org or ["Amazon"]:
            what_if(conn, org, args.as_of, args.repo, ws)
    if args.only in (None, "memory"):
        memory(conn, ws)
    if args.only in (None, "account"):
        account(conn, ws)
    if args.only in (None, "workspaces"):
        workspaces_section(conn)
    if args.only in (None, "coverage"):
        coverage_section(conn, ws)
    conn.close()


if __name__ == "__main__":
    main()
