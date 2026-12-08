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
CONSTRAINTS = {"Account": "key", "Deployment": "key"}


def snapshots(folder: Path = SNAPSHOTS) -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(folder.glob("*.json"))]


def sync(conn, folder: Path = SNAPSHOTS) -> dict:
    """Fold every saved account read into the store. Safe to run again: everything is merged on its key."""
    for label, prop in CONSTRAINTS.items():
        conn.execute(f"CREATE CONSTRAINT {label.lower()}_{prop} IF NOT EXISTS FOR (n:{label}) REQUIRE n.{prop} IS UNIQUE")
    conn.execute("MATCH (d:Deployment) DETACH DELETE d")
    conn.execute("MATCH (c:Account) DETACH DELETE c")
    done = {"accounts": 0, "apps": 0, "matched": 0}
    for snap in snapshots(folder):
        account = f"{snap['cloud']}:{snap['org']}"
        how = f"{snap['by']}, read {snap['read']}"
        conn.execute("MATCH (s:Service {name: $service}) MERGE (c:Account {key: $key}) "
                     "SET c.service = $service, c.org = $org, c.read = $read, c.by = $by MERGE (c)-[:WITH]->(s)",
                     {"key": account, "service": snap["service"], "org": snap["org"], "read": snap["read"], "by": snap["by"]})
        apps, places, stores = [], [], []
        for app in snap["apps"]:
            key = f"{account}:{app['name']}"
            machines = app["machines"]
            built = sorted({m["built_from"] for m in machines if m.get("built_from")})
            commits = sorted({m["commit"] for m in machines if m.get("commit")})
            release = app.get("last_release") or {}
            apps.append({
                "key": key, "name": app["name"], "account": account, "status": app["status"], "read": snap["read"],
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
        rows = lambda cypher, data, **p: data and conn.execute(cypher, {"rows": data, **p})
        rows("UNWIND $rows AS r MATCH (c:Account {key: r.account}) MERGE (d:Deployment {key: r.key}) SET d += r MERGE (c)-[:RUNS]->(d)", apps)
        region = "MERGE (g:Region {key: r.cloud + ':' + r.code}) ON CREATE SET g.cloud = r.cloud, g.code = r.code "
        rows("UNWIND $rows AS r MATCH (d:Deployment {key: r.key}) " + region +
             "MERGE (d)-[i:RUNS_IN]->(g) SET i.machines = r.machines, i.started = r.started, i.read = r.read, i.evidence = r.evidence", places)
        rows("UNWIND $rows AS r MATCH (d:Deployment {key: r.key}) " + region +
             "MERGE (d)-[i:STORES_IN]->(g) SET i.volumes = r.volumes, i.size_gb = r.size_gb, i.read = r.read, i.evidence = r.evidence", stores)
        # the joins: an app the code declares under the same name, and the repository its image says it was built from
        conn.execute("MATCH (c:Account {key: $key})-[:RUNS]->(d:Deployment), (a:Asset {kind: 'deploy'})-[:OF]->(:Service {name: $service}) "
                     "WHERE a.name = d.name MERGE (a)-[o:OBSERVED_AS]->(d) SET o.read = d.read",
                     {"key": account, "service": snap["service"]})
        conn.execute("MATCH (c:Account {key: $key})-[:RUNS]->(d:Deployment) WHERE d.built_from IS NOT NULL "
                     "MATCH (r:Repo) WHERE r.name = last(split(d.built_from, '/')) "
                     "MERGE (d)-[b:BUILT_FROM]->(r) SET b.commit = d.commit, b.evidence = 'image label GH_REPO=' + d.built_from",
                     {"key": account})
        done["accounts"] += 1
        done["apps"] += len(apps)
    conn.execute("MATCH (a:Asset) WHERE a.stated IS NOT NULL REMOVE a.stated, a.stated_text, a.stated_by, a.stated_on")
    for said in json.loads(STATED.read_text()) if STATED.is_file() else []:
        conn.execute("MATCH (a:Asset {kind: 'deploy'})-[:OF]->(:Service {name: $service}) WHERE a.name IN $apps "
                     "SET a.stated = $status, a.stated_text = $text, a.stated_by = $by, a.stated_on = $on", said)
    done["matched"] = conn.execute("MATCH (:Asset)-[:OBSERVED_AS]->(d:Deployment) RETURN count(DISTINCT d) AS n").fetchone()["n"] if done["apps"] else 0
    return done
