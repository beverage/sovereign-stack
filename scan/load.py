"""Write the graph into a single-file Relate store. One writer; the store is rebuilt from scratch each scan."""
from __future__ import annotations

from pathlib import Path

import relate

from .attribute import UNKNOWN
from .repo import RepoFacts
from .seed import HOP_TYPES, NAMED_UNDER, Seed, registry_name

ORG_FIELDS = ("entity", "located_in", "location_kind", "contract_law", "eu_entity", "eu_entity_located_in",
              "eu_location_kind", "eu_contract_law", "eu_source", "note", "source", "as_of",
              "default_entity", "default_entity_located_in")
OFFICE_KEYS = ("office", "office_kind", "office_source", "eu_office", "default_office")
CONSTRAINTS = {"Repo": "name", "Feature": "key", "File": "key", "Package": "key", "Service": "name", "Org": "name",
               "Asset": "key", "Region": "key", "Place": "name", "CalledApp": "key"}


def open_fresh(store: Path):
    if store.suffix == ".rl":
        if store.is_file():
            store.unlink()
        conn = relate.connect(str(store))
    else:
        # A directory store is emptied in place, not deleted, so `relate serve --read-only=live` can keep
        # following it while it is rebuilt. Anything else at that path is left alone.
        if store.exists() and not (store / "manifest.json").is_file():
            raise SystemExit(f"{store} exists and is not a Relate store; --store takes a .rl file or a store directory")
        conn = relate.connect(str(store))
        conn.execute("MATCH (n) DETACH DELETE n")
    for label, prop in CONSTRAINTS.items():
        conn.execute(f"CREATE CONSTRAINT {label.lower()}_{prop} IF NOT EXISTS FOR (n:{label}) REQUIRE n.{prop} IS UNIQUE")
    return conn


def _rows(conn, cypher: str, rows: list[dict], **params) -> None:
    if rows:
        conn.execute(cypher, {"rows": rows, **params})


def load_seed(conn, seed: Seed) -> None:
    _rows(conn, "UNWIND $rows AS r MERGE (o:Org {name: r.name}) SET o += r", [
        {**dict.fromkeys(ORG_FIELDS), "incorporated_in": "unknown", **{k: v for k, v in o.items() if k not in OFFICE_KEYS}}
        for o in seed.orgs
    ])
    # Where things are: places, the regions a cloud documents, and each organisation's offices.
    _rows(conn, "UNWIND $rows AS r MERGE (p:Place {name: r.name}) SET p += r",
          [{"precision": None, **p} for p in seed.places])
    _rows(conn, "UNWIND $rows AS r MATCH (p:Place {name: r.place}) MERGE (g:Region {key: r.cloud + ':' + r.code}) "
                "SET g.cloud = r.cloud, g.code = r.code, g.label = r.label, g.source = r.source, g.as_of = r.as_of "
                "MERGE (g)-[:AT]->(p)", seed.regions)
    _rows(conn, "UNWIND $rows AS r MATCH (o:Org {name: r.org}), (p:Place {name: r.place}) "
                "MERGE (o)-[x:OFFICE {role: r.role}]->(p) SET x.entity = r.entity, x.kind = r.kind, x.source = r.source",
          [row for o in seed.orgs for row in (
              {"org": o["name"], "place": o.get("office"), "role": "head", "entity": o.get("entity") or o["name"],
               "kind": o.get("office_kind"), "source": o.get("office_source") or o.get("source")},
              {"org": o["name"], "place": o.get("eu_office"), "role": "eu", "entity": o.get("eu_entity"),
               "kind": o.get("eu_location_kind"), "source": o.get("eu_source")},
              {"org": o["name"], "place": o.get("default_office"), "role": "default", "entity": o.get("default_entity"),
               "kind": None, "source": o.get("source")},
          ) if row["place"]])
    _rows(conn, "UNWIND $rows AS r MERGE (s:Service {name: r.name}) SET s += r", [
        {"name": s.name, "kind": s.kind, "interface": s.interface, "open_source": s.open_source, "cloud": s.cloud,
         "region_set": s.region_set, "region_note": s.region_note}
        for s in seed.services.values()
    ] + [{"name": UNKNOWN, "kind": "unknown", "interface": None, "open_source": None, "cloud": None,
          "region_set": None, "region_note": None}])
    _rows(conn, "UNWIND $rows AS r MATCH (s:Service {name: r.service}), (o:Org {name: r.org}) "
                "MERGE (s)-[b:OPERATED_BY]->(o) SET b.role = r.role",
          [{"service": s.name, "org": s.operator, "role": s.operator_role} for s in seed.services.values() if s.operator])
    for rel in HOP_TYPES:  # relationship types cannot be parameters; HOP_TYPES is a fixed list
        _rows(conn, f"UNWIND $rows AS r MATCH (a:Service {{name: r.from}}), (b:Service {{name: r.to}}) "
                    f"MERGE (a)-[h:{rel}]->(b) SET h.source = r.source, h.as_of = r.as_of, h.note = r.note",
              [{"source": None, "as_of": None, "note": None, **h} for h in seed.hops if h["rel"] == rel])
    _rows(conn, "UNWIND $rows AS r MATCH (a:Org {name: r.org}), (b:Org {name: r.by}) "
                "MERGE (a)-[q:ACQUIRED_BY]->(b) SET q.date = r.date, q.source = r.source, q.as_of = r.as_of, q.note = r.note",
          [{"note": None, **a} for a in seed.acquisitions])
    # Domain endings: what IANA's record says of each registry, and the hop from each service that answers under it.
    _rows(conn, "UNWIND $rows AS r MATCH (s:Service {name: r.name}) SET s.ending = r.ending, s.territory = r.territory, "
                "s.technical = r.technical, s.source = r.source, s.as_of = r.as_of, s.note = r.note",
          [{"name": registry_name(e["name"]), "ending": e["name"], "territory": e.get("territory"), "technical": e.get("technical"),
            "source": e["source"], "as_of": e.get("as_of"), "note": e.get("note")} for e in seed.endings.values()])
    _rows(conn, f"UNWIND $rows AS r MATCH (a:Service {{name: r.from}}), (b:Service {{name: r.to}}) "
                f"MERGE (a)-[h:{NAMED_UNDER}]->(b) SET h.source = r.source, h.as_of = r.as_of, h.note = r.note", seed.names)


def load_repo(conn, facts: RepoFacts, uses: list[dict], seed: Seed) -> None:
    repo = facts.name
    conn.execute("MERGE (r:Repo {name: $name}) SET r.commit = $commit, r.url = $url",
                 {"name": repo, "commit": facts.commit, "url": facts.url})
    _rows(conn, "UNWIND $rows AS r MATCH (repo:Repo {name: $repo}) "
                "MERGE (f:Feature {key: $repo + ':' + r.name}) SET f.name = r.name MERGE (repo)-[:HAS]->(f)",
          [{"name": f} for f in sorted(facts.features)], repo=repo)

    pk = facts.packages
    _rows(conn, "UNWIND $rows AS r MERGE (p:Package {key: r.key}) "
                "SET p.name = r.name, p.version = r.version, p.eco = r.eco, p.locked = r.locked",
          sorted(pk.nodes.values(), key=lambda n: n["key"]))
    _rows(conn, "UNWIND $rows AS r MATCH (a:Package {key: r.a}), (b:Package {key: r.b}) MERGE (a)-[:DEPENDS_ON]->(b)",
          [{"a": a, "b": b} for a, b in sorted(pk.depends)])
    _rows(conn, "UNWIND $rows AS r MATCH (repo:Repo {name: $repo}), (p:Package {key: r.key}) "
                "MERGE (repo)-[d:DECLARES {declared_in: r.declared_in}]->(p) SET d.dev = r.dev",
          [{"key": k, "declared_in": where, "dev": dev} for k, where, dev in sorted(pk.declared)], repo=repo)
    clients = []
    for node in pk.nodes.values():
        svc = seed.by_npm(node["name"]) if node["eco"] == "npm" else seed.by_pypi(node["name"])
        if svc:
            clients.append({"key": node["key"], "service": svc.name})
    _rows(conn, "UNWIND $rows AS r MATCH (p:Package {key: r.key}), (s:Service {name: r.service}) MERGE (p)-[:CLIENT_OF]->(s)",
          sorted(clients, key=lambda c: c["key"]))

    # Every source file is a node, so imports can be followed; data files only when they name a service.
    in_graph = sorted(facts.code | {u["file"] for u in uses})
    _rows(conn, "UNWIND $rows AS r MATCH (feat:Feature {key: $repo + ':' + r.feature}) "
                "MERGE (f:File {key: $repo + ':' + r.file}) SET f.path = r.file, f.test = r.test, f.probe = r.probe, f.repo = $repo "
                "MERGE (f)-[:PART_OF]->(feat)",
          [{"file": f, **facts.files[f]} for f in in_graph], repo=repo)
    _rows(conn, "UNWIND $rows AS r MATCH (a:File {key: $repo + ':' + r.file}), (b:File {key: $repo + ':' + r.target}) "
                "MERGE (a)-[i:IMPORTS]->(b) SET i.line = r.line",
          [e for e in facts.file_imports if e["file"] in facts.code and e["target"] in facts.code], repo=repo)
    _rows(conn, "UNWIND $rows AS r MATCH (a:File {key: $repo + ':' + r.file}), (p:Package {key: r.key}) "
                "MERGE (a)-[i:IMPORTS]->(p) SET i.line = r.line",
          [e for e in facts.package_imports if e["file"] in facts.code], repo=repo)
    _rows(conn, "UNWIND $rows AS r MATCH (f:File {key: $repo + ':' + r.file}), (s:Service {name: r.service}) "
                "MERGE (f)-[u:USES {via: r.via}]->(s) "
                "SET u.direct = r.direct, u.evidence = r.evidence, u.basis = r.basis, "
                "    u.confidence = r.confidence, u.alt_local = r.alt_local, u.mode = r.mode, u.mode_basis = r.mode_basis, "
                "    u.candidate = r.candidate",
          [{**u, **facts.files[u["file"]]} for u in uses], repo=repo)
    _rows(conn, "UNWIND $rows AS r MATCH (repo:Repo {name: $repo}), (s:Service {name: r.service}) "
                "MERGE (repo)-[d:DEPLOYS_TO {evidence: r.evidence}]->(s) SET d.confidence = r.confidence, d.detail = r.detail",
          facts.deploys, repo=repo)


def load_assets(conn, assets: list[dict]) -> None:
    """What a repository depends on that runs somewhere, and the region when the repository names one."""
    _rows(conn, "UNWIND $rows AS r MATCH (repo:Repo {name: r.repo}), (s:Service {name: r.service}) "
                "MERGE (a:Asset {key: r.key}) SET a.repo = r.repo, a.kind = r.kind, a.name = r.name "
                "MERGE (repo)-[:HAS_ASSET]->(a) MERGE (a)-[:OF]->(s)", assets)
    # A region code with no row in the seed table still becomes a Region; it just has no place.
    _rows(conn, "UNWIND $rows AS r MATCH (a:Asset {key: r.key}) "
                "MERGE (g:Region {key: r.cloud + ':' + r.code}) ON CREATE SET g.cloud = r.cloud, g.code = r.code "
                "MERGE (a)-[i:IN]->(g) SET i.evidence = r.evidence, i.text = r.text, i.basis = r.basis, i.confidence = r.confidence",
          [a for a in assets if a["code"]])


def load_calls(conn, calls: list[dict]) -> None:
    """Edges between repositories. Runs after every repository is loaded."""
    _rows(conn, "UNWIND $rows AS r MATCH (f:File {key: r.repo + ':' + r.file}), (t:Repo {name: r.target}) "
                "MERGE (f)-[c:CALLS {app: r.app}]->(t) "
                "SET c.via = r.via, c.evidence = r.evidence, c.basis = r.basis, c.confidence = r.confidence, c.alt_local = r.alt_local",
          calls)


def load_called_apps(conn, rows: list[dict]) -> None:
    """An app a file names by its address and that no scanned repository deploys: kept, with the file and line that names it."""
    _rows(conn, "UNWIND $rows AS r MATCH (f:File {key: r.repo + ':' + r.file}) "
                "MERGE (a:CalledApp {key: r.key}) SET a.name = r.app, a.host = r.host, a.platform = r.platform "
                "MERGE (f)-[c:CALLS_APP {app: r.app}]->(a) "
                "SET c.via = r.via, c.evidence = r.evidence, c.basis = r.basis, c.confidence = r.confidence, c.alt_local = r.alt_local",
          rows)
