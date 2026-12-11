"""Draw the store as a map: where each dependency runs, who you sign with, and who controls it.

Builds, from a store read read-only, the data of the Where it runs view (pages.py bakes it into index.html;
serve.py hands it to a live page). Nothing on the page is
typed in by hand: every pin, line and label comes from a query below, and each carries the evidence
the scan recorded. A dependency with no region written in the code is shown as such, not placed.
"""
from __future__ import annotations

import datetime
import json
from pathlib import Path

import relate

import workspaces

HERE = Path(__file__).resolve().parent
EU = ["AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT", "LV", "LT", "LU",
      "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE"]
# ISO 3166-1 numeric codes of the same 27, as the world outline file identifies countries.
EU_NUMERIC = {"040", "056", "100", "191", "196", "203", "208", "233", "246", "250", "276", "300", "348", "372", "380",
              "428", "440", "442", "470", "528", "616", "620", "642", "703", "705", "724", "752"}

# Every asset with its region and place, when the repository writes one down. An asset is left out
# only when all the repository's evidence for it is the address of another scanned repository's app
# (levelang-app calling levelang-backend.fly.dev is not itself a Fly.io customer); that app's own
# repository carries the asset. Anything the repository reaches in its own right stays.
ASSETS = """
MATCH (a:Asset)-[:OF]->(s:Service)
OPTIONAL MATCH (a)-[i:IN]->(g:Region)
OPTIONAL MATCH (g)-[:AT]->(p:Place)
WITH a, s, i, g, p
WHERE g IS NOT NULL OR a.kind = 'deploy'
   OR EXISTS { (f:File {repo: a.repo})-[u:USES]->(s)
               WHERE NOT f.test AND NOT f.probe
                 AND NOT EXISTS { (:File {repo: a.repo})-[c:CALLS]->(:Repo) WHERE c.via = u.via } }
RETURN a.repo AS repo, a.kind AS kind, a.name AS name, s.name AS service, g.cloud AS cloud, g.code AS code,
       g.label AS label, g.source AS region_source, p.name AS place,
       i.evidence AS evidence, i.text AS text, i.basis AS basis, i.confidence AS confidence
ORDER BY service, code, repo, name
"""

# What a DNS zone's own records name (an account read): who receives its mail, who may send it, who may issue its
# certificates. None of it is in the code; each such service is drawn as a dependency of the zone. It has a region
# only where a hostname the record names carries one (NAMES_IN, account/__init__.py): an MX record naming
# feedback-smtp.eu-west-1.amazonses.com puts Amazon SES in eu-west-1; an SPF include of amazonses.com puts it nowhere.
ZONE_RELS = "RECEIVES_MAIL_AT|SENDS_MAIL_VIA|CERTIFICATES_FROM"
# What a connected account holds, in a region it names: a bucket, an inference profile, an app's machines or volumes.
# Each is drawn where the account says, beside what the code says, and joined to a project only where the read joins it.
HELD_AT = "(:Account)-[:RUNS]->(:Deployment)-[:RUNS_IN|STORES_IN]->(:Region)"
ON_MAP = (f"(EXISTS {{ (:Asset)-[:OF]->(s) }} OR EXISTS {{ (:Zone)-[:{ZONE_RELS}]->(s) }}"
          " OR EXISTS { (:Account)-[:RUNS]->(d:Deployment)-[:OF]->(s) WHERE EXISTS { (d)-[:RUNS_IN|STORES_IN]->(:Region) } }"
          " OR EXISTS { (c:Account)-[:WITH]->(s) WHERE EXISTS { (c)-[:RUNS]->(d:Deployment) WHERE NOT EXISTS { (d)-[:OF]->(:Service) }"
          " AND EXISTS { (d)-[:RUNS_IN|STORES_IN]->(:Region) } } })")
HELD = """
MATCH (c:Account)-[:RUNS]->(d:Deployment)-[i:RUNS_IN|STORES_IN]->(g:Region)
OPTIONAL MATCH (d)-[:OF]->(of:Service)
OPTIONAL MATCH (c)-[:WITH]->(w:Service)
OPTIONAL MATCH (g)-[:AT]->(p:Place)
OPTIONAL MATCH (a:Asset)-[:OBSERVED_AS]->(d)
WITH c, d, i, g, p, coalesce(of.name, w.name) AS service, collect(DISTINCT a.repo) AS repos
RETURN c.key AS account, c.service AS provider, c.org AS org, c.read AS read, c.constructed AS constructed,
       d.kind AS kind, d.name AS name, d.model AS model, d.region AS asked_in, service, type(i) AS rel,
       g.cloud AS cloud, g.code AS code, g.label AS label, g.source AS region_source, p.name AS place,
       i.basis AS basis, i.evidence AS evidence, i.machines AS machines, i.volumes AS volumes, repos
ORDER BY service, code, name
"""
ZONE_NAMED = f"""
MATCH (z:Zone)-[r:{ZONE_RELS}]->(s:Service)
RETURN z.name AS zone, type(r) AS rel, s.name AS service, r.names AS names, r.evidence AS evidence, r.read AS read
ORDER BY service, zone, rel
"""
ZONE_PLACED = """
MATCH (z:Zone)-[i:NAMES_IN]->(g:Region)
OPTIONAL MATCH (g)-[:AT]->(p:Place)
RETURN z.name AS zone, i.rel AS rel, i.service AS service, i.names AS names, i.evidence AS evidence, i.read AS read,
       i.basis AS basis, g.cloud AS cloud, g.code AS code, g.label AS label, g.source AS region_source, p.name AS place
ORDER BY service, zone, rel, code
"""

# From each service on the map: through hidden hops to whoever operates the far end, and from
# that operator up through acquisitions to the company nobody else owns.
CHAINS = """
MATCH p = (s:Service)-[:ROUTES_TO|SERVES|HOSTED_ON]->{0,3}(t:Service)-[b:OPERATED_BY]->(op:Org)
WHERE """ + ON_MAP + """
MATCH (op)-[:ACQUIRED_BY]->{0,3}(top:Org)
WHERE NOT EXISTS { (top)-[:ACQUIRED_BY]->(:Org) }
RETURN s.name AS service, [n IN nodes(p) | n.name] AS chain, b.role AS role, op.name AS op, top.name AS top,
       [r IN relationships(p) | r.source] AS sources
ORDER BY service, size(chain), chain
"""

ORGS = """
MATCH (o:Org)
OPTIONAL MATCH (o)-[x:OFFICE]->(p:Place)
RETURN o.name AS name, o.entity AS entity, o.incorporated_in AS incorporated_in, o.located_in AS located_in,
       o.source AS source, o.as_of AS as_of, o.eu_entity AS eu_entity, o.eu_entity_located_in AS eu_in,
       o.default_entity AS default_entity, o.default_entity_located_in AS default_in,
       collect(CASE WHEN x IS NULL THEN null ELSE {role: x.role, place: p.name, entity: x.entity, kind: x.kind, source: x.source} END) AS offices
ORDER BY name
"""

PLACES = "MATCH (p:Place) RETURN p.name AS name, p.country AS country, p.lat AS lat, p.lon AS lon, p.precision AS precision"

# How much code reaches each service, per repository (tests, benchmarks and spikes left out).
USES = """
MATCH (f:File)-[u:USES]->(s:Service {kind: 'hosted'})
WHERE NOT f.test AND NOT f.probe
RETURN f.repo AS repo, s.name AS service, count(DISTINCT f) AS files,
       count(DISTINCT CASE WHEN coalesce(u.mode, 'call') = 'call' THEN f END) AS calling,
       count(DISTINCT CASE WHEN u.candidate IS NULL THEN f END) AS confirmed, min(u.candidate) AS candidate,
       min(u.evidence + '  (' + u.via + ')') AS example
"""

DEPLOYS = "MATCH (r:Repo)-[d:DEPLOYS_TO]->(s:Service) RETURN r.name AS repo, s.name AS service, collect(d.evidence) AS evidence"
# Who decides where each service runs (seed/providers.toml, region_set): what would settle a missing region.
REGION_SET = "MATCH (s:Service) WHERE s.region_set IS NOT NULL RETURN s.name AS name, s.region_set AS set, s.region_note AS note"
REPOS = "MATCH (r:Repo) RETURN r.name AS name, r.commit AS commit ORDER BY name"
# The registry each service's hostnames are named under (seed/providers.toml [[ending]], from IANA's root zone
# database), and the organisation that manages it. A name resolves only while its registry runs; not control.
NAMES = """
MATCH (s:Service)-[n:NAMED_UNDER]->(r:Service)-[:OPERATED_BY]->(o:Org)
WHERE """ + ON_MAP + """
RETURN s.name AS service, r.name AS registry, r.ending AS ending, r.territory AS territory, o.name AS org,
       n.note AS note, r.source AS source, r.as_of AS as_of
ORDER BY service, ending
"""
# Lines of a project's own prose the agent recorded (memory says), by the services they name. Shown as what the
# documents say; nothing is placed or linked by them.
DOCUMENTS = """
MATCH (d:Fact {kind: 'document'})-[:ABOUT]->(r:Repo), (d)-[:NAMES]->(s:Service)
RETURN r.name AS repo, s.name AS service, d.id AS id, d.evidence AS evidence, d.quote AS quote, d.setting AS setting
ORDER BY repo, service, toInteger(substring(d.id, 1))
"""
# What public DNS showed for a hostname a project's own code writes for a service (resolve/, saved reads).
# Never a region the code states: the page shows it as DNS evidence with its date, and places nothing by it.
DNS = """
MATCH (a:Asset)-[:RESOLVED_AS]->(r:Resolution), (a)-[:OF]->(s:Service)
OPTIONAL MATCH (r)-[:ANSWERS_IN]->(g:Region)
OPTIONAL MATCH (r)-[:FRONTED_BY]->(fo:Org)
OPTIONAL MATCH (r)-[:ANSWERS_FROM {shows: 'holder'}]->(ho:Org)
RETURN a.repo AS repo, s.name AS service, r.name AS host, r.read AS read,
       collect(DISTINCT g.cloud + '|' + g.code + '|' + coalesce(g.label, '')) AS regions,
       collect(DISTINCT fo.name) AS fronts, collect(DISTINCT ho.name) AS holders
ORDER BY repo, service, host
"""


def world_outline(path: Path) -> dict:
    """Country outlines from a TopoJSON file (world-atlas countries-110m), as rings of [lon, lat]."""
    if not path.is_file():
        return {"eu": [], "other": [], "missing": str(path.name)}
    topo = json.loads(path.read_text())
    (sx, sy), (tx, ty) = topo["transform"]["scale"], topo["transform"]["translate"]
    arcs = []
    for arc in topo["arcs"]:
        x = y = 0
        points = []
        for dx, dy in arc:
            x, y = x + dx, y + dy
            points.append((round(x * sx + tx, 2), round(y * sy + ty, 2)))
        arcs.append(points)

    def ring(indices: list[int]) -> list[float]:
        points: list[tuple[float, float]] = []
        for i in indices:
            part = arcs[i] if i >= 0 else arcs[~i][::-1]
            points += part[1:] if points else part
        return [n for point in points for n in point]

    # Natural Earth, the source of this file, draws who holds the ground, so its Russia includes Crimea.
    # This map draws the border the UN General Assembly recognises (resolution 68/262) and the EU keeps to:
    # Crimea is part of Ukraine. The downloaded file is left as it is; the outline is corrected here.
    countries = {g.get("id"): g for g in topo["objects"]["countries"]["geometries"]}
    russia, ukraine = countries.get("643"), countries.get("804")
    if russia and ukraine and russia["type"] == "MultiPolygon" and ukraine["type"] == "Polygon":
        mainland = ukraine["arcs"][0]
        for polygon in russia["arcs"]:
            coast = polygon[0]
            points = [point for i in coast for point in arcs[i if i >= 0 else ~i]]
            if not all(32 <= lon <= 37 and 44 <= lat <= 46.6 for lon, lat in points):
                continue
            shared = [k for k, i in enumerate(coast) if ~i in mainland]
            if len(shared) == 1:  # the land border at the isthmus: Ukraine's outline now goes round the peninsula instead
                k, at = shared[0], mainland.index(~coast[shared[0]])
                ukraine["arcs"] = [mainland[:at] + coast[k + 1:] + coast[:k] + mainland[at + 1:]]
                russia["arcs"] = [other for other in russia["arcs"] if other is not polygon]
            break

    out = {"eu": [], "other": []}
    for geom in topo["objects"]["countries"]["geometries"]:
        if geom.get("id") == "010":  # Antarctica: off the bottom of every view
            continue
        polygons = geom["arcs"] if geom["type"] == "MultiPolygon" else [geom["arcs"]]
        bucket = out["eu" if geom.get("id") in EU_NUMERIC else "other"]
        for polygon in polygons:
            bucket.append(ring(polygon[0]))  # outer ring only
    return out


def by_service(rows: list[dict]) -> dict:
    out: dict[str, list] = {}
    for r in rows:
        out.setdefault(r.pop("service"), []).append(r)
    return out


def zones_named(named: list[dict], placed: list[dict]) -> list[dict]:
    """What each zone names, one row per kind of record, service and region: the names that carry a region code under
    that region, and the names that carry none in a row with no region, which is drawn on the shelf."""
    none = dict.fromkeys(("basis", "cloud", "code", "label", "region_source", "place"))
    out = []
    for row in named:
        here = [p for p in placed if (p["zone"], p["rel"], p["service"]) == (row["zone"], row["rel"], row["service"])]
        carried = {name for p in here for name in p["names"]}
        rest = [name for name in row["names"] or [] if name not in carried]
        out += here
        if rest or not here:
            out.append({**row, **none, "names": rest if here else row["names"]})
    return out


def documents(rows: list[dict]) -> dict:
    """The recorded document lines by 'repo|service'."""
    out: dict[str, list] = {}
    for r in rows:
        out.setdefault(f"{r['repo']}|{r['service']}", []).append(
            {"id": r["id"], "evidence": r["evidence"].split(" ", 1)[-1], "quote": r["quote"], "setting": r["setting"]})
    return out


def dns_reads(rows: list[dict]) -> dict:
    """The saved DNS reads by 'repo|service': each hostname, its date, and what it showed."""
    out: dict[str, list] = {}
    for r in rows:
        regions = [dict(zip(("cloud", "code", "label"), k.split("|"))) for k in r["regions"]]
        out.setdefault(f"{r['repo']}|{r['service']}", []).append(
            {"host": r["host"], "read": r["read"], "regions": regions, "fronts": r["fronts"], "holders": r["holders"]})
    return out


def collect(conn, outline: Path) -> dict:
    rows = lambda q: [dict(r) for r in conn.execute(q)]
    services: dict[str, list] = {}
    for r in rows(CHAINS):
        services.setdefault(r["service"], []).append(
            {"hops": len(r["chain"]) - 2, "via": r["chain"][1:-1], "role": r["role"], "op": r["op"], "top": r["top"],
             "sources": [x for x in r["sources"] if x]})
    orgs = {}
    for r in rows(ORGS):
        offices = {o["role"]: {k: o[k] for k in ("place", "entity", "kind", "source")} for o in r.pop("offices") if o}
        orgs[r["name"]] = {**r, "offices": offices}
    return {
        "generated": datetime.date.today().isoformat(),
        "eu": EU,
        "repos": rows(REPOS),
        "workspaces": workspaces.overview(conn),  # which workspace holds what, and the calls that cross between them
        "places": {r["name"]: r for r in rows(PLACES)},
        "orgs": orgs,
        "services": services,
        "assets": rows(ASSETS),
        "uses": {f"{r['repo']}|{r['service']}": {"files": r["files"], "calling": r["calling"], "confirmed": r["confirmed"],
                                                 "candidate": r["candidate"], "example": r["example"]} for r in rows(USES)},
        "deploys": {f"{r['repo']}|{r['service']}": r["evidence"] for r in rows(DEPLOYS)},
        "region_set": {r["name"]: {"set": r["set"], "note": r["note"]} for r in rows(REGION_SET)},
        "dns": dns_reads(rows(DNS)),
        "zones": zones_named(rows(ZONE_NAMED), rows(ZONE_PLACED)),
        "held": [r for r in rows(HELD) if r["service"]],
        "names": by_service(rows(NAMES)),
        "documents": documents(rows(DOCUMENTS)),
        "world": world_outline(outline),
    }
