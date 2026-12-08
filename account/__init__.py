"""A second source beside the code: what a provider account shows is running.

The scan reads what a repository declares. An account shows what is deployed: which apps exist, where
their machines run, when they were last released, which settings are set (names only, never values),
and which repository and commit each running image was built from.

A read is saved as one file under account/snapshots/ and folded into the store by `sync`, which every
scan calls, so the store can be rebuilt from a clone without access to the account. What the account
shows is kept beside what the code declares and never overwrites it: where the two differ, the
queries say so.

A third, weaker kind of source sits in account/stated.json: what the owner has said about a declared
deployment ("there is no production stack"). It is kept as a statement, with who said it and when, and
is never presented as something read from an account.
"""
from __future__ import annotations

import json
from pathlib import Path

SNAPSHOTS = Path(__file__).resolve().parent / "snapshots"
STATED = Path(__file__).resolve().parent / "stated.json"
CONSTRAINTS = {"Account": "key", "Deployment": "key", "Zone": "name", "Host": "name"}


def snapshots(folder: Path = SNAPSHOTS) -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(folder.glob("*.json"))]


def sync(conn, seed=None, folder: Path = SNAPSHOTS) -> dict:
    """Fold every saved account read into the store. Safe to run again: it clears what it wrote and writes it anew."""
    for label, prop in CONSTRAINTS.items():
        conn.execute(f"CREATE CONSTRAINT {label.lower()}_{prop} IF NOT EXISTS FOR (n:{label}) REQUIRE n.{prop} IS UNIQUE")
    for label in ("Host", "Zone", "Deployment", "Account"):
        conn.execute(f"MATCH (n:{label}) DETACH DELETE n")
    conn.execute("MATCH (:Repo)-[f:FRONTED_BY]->(:Service) DELETE f")
    done = {"accounts": 0, "apps": 0, "hosts": 0, "matched": 0}
    # platforms first: a hostname can only be joined to an app that is already in the graph
    for snap in sorted(snapshots(folder), key=lambda s: s["cloud"] == "cloudflare"):
        account = f"{snap['cloud']}:{snap['org']}"
        conn.execute("MATCH (s:Service {name: $service}) MERGE (c:Account {key: $key}) "
                     "SET c.service = $service, c.org = $org, c.read = $read, c.by = $by MERGE (c)-[:WITH]->(s)",
                     {"key": account, "service": snap["service"], "org": snap["org"], "read": snap["read"], "by": snap["by"]})
        done["accounts"] += 1
        if snap["cloud"] == "cloudflare":
            done["apps"] += _apps(conn, snap, account, _pages(snap))
            done["hosts"] += _hosts(conn, snap, account, seed)
        else:
            done["apps"] += _apps(conn, snap, account, snap["apps"])
    conn.execute("MATCH (a:Asset) WHERE a.stated IS NOT NULL REMOVE a.stated, a.stated_text, a.stated_by, a.stated_on")
    for said in json.loads(STATED.read_text()) if STATED.is_file() else []:
        conn.execute("MATCH (a:Asset {kind: 'deploy'})-[:OF]->(:Service {name: $service}) WHERE a.name IN $apps "
                     "SET a.stated = $status, a.stated_text = $text, a.stated_by = $by, a.stated_on = $on", said)
    done["matched"] = conn.execute("MATCH (:Asset)-[:OBSERVED_AS]->(d:Deployment) RETURN count(DISTINCT d) AS n").fetchone()["n"] if done["apps"] else 0
    return done


def _rows(conn, cypher: str, data: list[dict], **params) -> None:
    if data:
        conn.execute(cypher, {"rows": data, **params})


def _pages(snap: dict) -> list[dict]:
    """A Pages project in the shape of an app: no machines, and the repository it is built from."""
    return [{"name": p["name"], "kind": "pages", "status": "deployed", "volumes": [], "env_names": [], "secret_names": [],
             "machines": [], "built_from": p.get("built_from"), "last_release": None,
             "hostnames": sorted(set(p.get("domains") or []) | ({p["subdomain"]} if p.get("subdomain") else set()))}
            for p in snap.get("pages", [])]


def _apps(conn, snap: dict, account: str, listed: list[dict]) -> int:
    how = f"{snap['by']}, read {snap['read']}"
    apps, places, stores = [], [], []
    for app in listed:
        key = f"{account}:{app['name']}"
        machines = app["machines"]
        built = sorted({m["built_from"] for m in machines if m.get("built_from")} | ({app["built_from"]} if app.get("built_from") else set()))
        commits = sorted({m["commit"] for m in machines if m.get("commit")})
        release = app.get("last_release") or {}
        apps.append({
            "key": key, "name": app["name"], "account": account, "kind": app.get("kind", "app"), "status": app["status"], "read": snap["read"],
            "machines": len(machines), "started": sum(m["state"] == "started" for m in machines),
            "built_from": built[0] if len(built) == 1 else None, "commit": commits[0] if len(commits) == 1 else None,
            "last_release": release.get("at"), "last_release_status": release.get("status"),
            "env_names": app["env_names"], "secret_names": app["secret_names"], "hostnames": app["hostnames"],
            "evidence": how,
        })
        for code in sorted({m["region"] for m in machines}):
            here = [m for m in machines if m["region"] == code]
            places.append({"key": key, "cloud": snap["cloud"], "code": code, "machines": len(here),
                           "started": sum(m["state"] == "started" for m in here), "read": snap["read"],
                           "evidence": f"fly machine list -a {app['name']}: {how}"})
        for code in sorted({v["region"] for v in app["volumes"]}):
            here = [v for v in app["volumes"] if v["region"] == code]
            stores.append({"key": key, "cloud": snap["cloud"], "code": code, "volumes": len(here),
                           "size_gb": sum(v.get("size_gb") or 0 for v in here), "read": snap["read"],
                           "evidence": f"fly volumes list -a {app['name']}: {how}"})
    _rows(conn, "UNWIND $rows AS r MATCH (c:Account {key: r.account}) MERGE (d:Deployment {key: r.key}) SET d += r MERGE (c)-[:RUNS]->(d)", apps)
    region = "MERGE (g:Region {key: r.cloud + ':' + r.code}) ON CREATE SET g.cloud = r.cloud, g.code = r.code "
    _rows(conn, "UNWIND $rows AS r MATCH (d:Deployment {key: r.key}) " + region +
          "MERGE (d)-[i:RUNS_IN]->(g) SET i.machines = r.machines, i.started = r.started, i.read = r.read, i.evidence = r.evidence", places)
    _rows(conn, "UNWIND $rows AS r MATCH (d:Deployment {key: r.key}) " + region +
          "MERGE (d)-[i:STORES_IN]->(g) SET i.volumes = r.volumes, i.size_gb = r.size_gb, i.read = r.read, i.evidence = r.evidence", stores)
    # the joins: an app the code declares under the same name, and the repository its image says it was built from
    conn.execute("MATCH (c:Account {key: $key})-[:RUNS]->(d:Deployment), (a:Asset {kind: 'deploy'})-[:OF]->(:Service {name: $service}) "
                 "WHERE a.name = d.name MERGE (a)-[o:OBSERVED_AS]->(d) SET o.read = d.read",
                 {"key": account, "service": snap["service"]})
    conn.execute("MATCH (c:Account {key: $key})-[:RUNS]->(d:Deployment) WHERE d.built_from IS NOT NULL "
                 "MATCH (r:Repo) WHERE r.name = last(split(d.built_from, '/')) "
                 "MERGE (d)-[b:BUILT_FROM]->(r) SET b.commit = d.commit, b.evidence = 'built from ' + d.built_from + ', per the account'",
                 {"key": account})
    return len(apps)


def _hosts(conn, snap: dict, account: str, seed) -> int:
    """Hostnames a DNS account holds, each joined to what it leads to when something read says so."""
    how = f"{snap['by']}, read {snap['read']}"
    deployments = [dict(d) for d in conn.execute("MATCH (d:Deployment) RETURN d.key AS key, d.name AS name, d.hostnames AS hostnames, d.account AS account")]
    by_host = {h: d["key"] for d in deployments for h in d["hostnames"] or []}
    by_fly = {d["name"] + ".fly.dev": d["key"] for d in deployments if d["account"].startswith("fly:")}
    zones, hosts, to_app, to_service = [], {}, [], []
    for zone in snap["zones"]:
        records = zone["records"]
        zones.append({"name": zone["name"], "account": account, "status": zone.get("status"), "read": snap["read"],
                      "mail": sorted({r["target"] for r in records if r["type"] == "MX" and r.get("target")}),
                      "senders": sorted({d for r in records for d in r.get("spf_includes", [])}),
                      "nameservers": sorted({r["target"] for r in records if r["type"] == "NS" and r["name"] == zone["name"] and r.get("target")})})
        for r in records:
            if r["type"] not in ("A", "AAAA", "CNAME"):
                continue
            h = hosts.setdefault(r["name"], {"name": r["name"], "zone": zone["name"], "proxied": False, "target": None,
                                             "read": snap["read"], "evidence": f"DNS record in the zone {zone['name']}: {how}"})
            h["proxied"] = h["proxied"] or r["proxied"]
            h["target"] = h["target"] or r.get("target")
    for h in hosts.values():
        if h["target"] in by_fly or h["target"] in by_host:
            to_app.append({"host": h["name"], "key": by_fly.get(h["target"]) or by_host[h["target"]], "basis": f"its record points at {h['target']}"})
        elif h["name"] in by_host:
            to_app.append({"host": h["name"], "key": by_host[h["name"]], "basis": "the app holds a certificate for this name"})
        elif h["target"] and seed is not None and (svc := seed.by_host(h["target"])):
            to_service.append({"host": h["name"], "service": svc.name, "basis": f"its record points at {h['target']}"})
    _rows(conn, "UNWIND $rows AS r MATCH (c:Account {key: r.account}) MERGE (z:Zone {name: r.name}) SET z += r MERGE (c)-[:HOLDS]->(z)", zones)
    _rows(conn, "UNWIND $rows AS r MATCH (z:Zone {name: r.zone}) MERGE (h:Host {name: r.name}) SET h += r MERGE (z)-[:HAS_HOST]->(h)", list(hosts.values()))
    _rows(conn, "UNWIND $rows AS r MATCH (h:Host {name: r.host}), (d:Deployment {key: r.key}) MERGE (h)-[p:POINTS_TO]->(d) SET p.basis = r.basis", to_app)
    _rows(conn, "UNWIND $rows AS r MATCH (h:Host {name: r.host}), (s:Service {name: r.service}) MERGE (h)-[p:POINTS_TO]->(s) SET p.basis = r.basis", to_service)
    # a repository is fronted by the DNS provider when one of these names leads to an app it deploys or was built into
    conn.execute("MATCH (:Account {key: $key})-[:HOLDS]->(:Zone)-[:HAS_HOST]->(h:Host)-[:POINTS_TO]->(d:Deployment), (s:Service {name: $service}) "
                 "OPTIONAL MATCH (a:Asset)-[:OBSERVED_AS]->(d) OPTIONAL MATCH (d)-[:BUILT_FROM]->(b:Repo) "
                 "WITH h, d, s, collect(DISTINCT a.repo) + collect(DISTINCT b.name) AS names UNWIND names AS name "
                 "MATCH (r:Repo {name: name}) MERGE (r)-[f:FRONTED_BY {host: h.name}]->(s) "
                 "SET f.mode = CASE WHEN h.proxied THEN 'proxied' ELSE 'dns only' END, f.app = d.name, f.read = h.read, f.evidence = h.evidence",
                 {"key": account, "service": snap["service"]})
    return len(hosts)
