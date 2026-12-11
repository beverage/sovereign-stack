"""A second source beside the code: what a provider account shows is running.

The scan reads what a repository declares. An account shows what is deployed: which apps exist, where
their machines run, when they were last released, which settings are set (names only, never values),
and which repository and commit each running image was built from.

A read is saved as one file under account/snapshots/ and folded into the store by `sync`, which every
scan calls, so the store can be rebuilt from a clone without access to the account. A constructed
example's reads live apart, under fixtures/accounts/, carry "constructed": true and say so in every piece
of evidence; no scan folds them in, only a run of the lead that follows them. What the account
shows is kept beside what the code declares and never overwrites it: where the two differ, the
queries say so.

A third, weaker kind of source sits in account/stated.json: what the owner has said. Two kinds of
entry: about a declared deployment ("there is no production stack"), and about a domain ("this domain
is that repository", an entry with "kind": "serves"). Each is kept as a statement, with who said it and
when, and is never presented as something read from an account. Where a read covers the same ground,
both are kept and the statement says whether the read agrees: nothing is resolved in favour of either.

Edges this module writes between a repository and a provider, none of them from the code:
(Repo)-[:FRONTED_BY]->(Service), a hostname in a DNS account leads to it; (Repo)-[:RUNS_ON]->(Service),
an account shows a project built from it (basis "account read") or the owner says its domain is that
repository and the DNS record points at the provider (basis "stated"). The code's own claim stays on
(Repo)-[:DEPLOYS_TO]->(Service), so a repository with RUNS_ON and no DEPLOYS_TO is one the account
shows running and no file in the code declares.
"""
from __future__ import annotations

import json
from pathlib import Path

from scan.seed import ending_of

SNAPSHOTS = Path(__file__).resolve().parent / "snapshots"
STATED = Path(__file__).resolve().parent / "stated.json"
CONSTRAINTS = {"Account": "key", "Deployment": "key", "Zone": "name", "Host": "name"}


def provenance(snap: dict) -> str:
    """Who made a read and when, as evidence says it. A constructed read (an example's, never a real account's) says so.

    A read of a simulated account (sim/) was made through the reader, so it was read; its `by` names the simulation.
    """
    return f"{snap['by']}, written {snap['read']}" if snap.get("constructed") and not snap.get("simulated") else f"{snap['by']}, read {snap['read']}"


def snapshots(folder: Path = SNAPSHOTS) -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(folder.glob("*.json"))]


def sync(conn, seed=None, folder: Path = SNAPSHOTS, stated: Path = STATED) -> dict:
    """Fold every saved account read and statement into the store. Safe to run again: it clears what it wrote and writes it anew."""
    for label, prop in CONSTRAINTS.items():
        conn.execute(f"CREATE CONSTRAINT {label.lower()}_{prop} IF NOT EXISTS FOR (n:{label}) REQUIRE n.{prop} IS UNIQUE")
    for label in ("Host", "Zone", "Deployment", "Account"):
        conn.execute(f"MATCH (n:{label}) DETACH DELETE n")
    conn.execute("MATCH (:Repo)-[f:FRONTED_BY]->(:Service) DELETE f")
    conn.execute("MATCH (:Repo)-[x:RUNS_ON]->(:Service) DELETE x")
    done = {"accounts": 0, "apps": 0, "hosts": 0, "matched": 0, "statements": 0}
    # platforms first: a hostname can only be joined to an app that is already in the graph
    for snap in sorted(snapshots(folder), key=lambda s: s["cloud"] == "cloudflare"):
        account = f"{snap['cloud']}:{snap['org']}"
        conn.execute("MATCH (s:Service {name: $service}) MERGE (c:Account {key: $key}) "
                     "SET c.service = $service, c.org = $org, c.read = $read, c.by = $by, c.constructed = $constructed MERGE (c)-[:WITH]->(s)",
                     {"key": account, "service": snap["service"], "org": snap["org"], "read": snap["read"], "by": snap["by"],
                      "constructed": bool(snap.get("constructed"))})
        done["accounts"] += 1
        if snap["cloud"] == "cloudflare":
            done["apps"] += _apps(conn, snap, account, _pages(snap))
            done["hosts"] += _hosts(conn, snap, account, seed)
        elif snap["cloud"] == "vercel":
            done["apps"] += _apps(conn, snap, account, _projects(snap))
            _vercel(conn, snap, account)
        elif snap["cloud"] == "aws":
            done["apps"] += _aws(conn, snap, account)
        else:
            done["apps"] += _apps(conn, snap, account, snap["apps"])
    conn.execute("MATCH (a:Asset) WHERE a.stated IS NOT NULL REMOVE a.stated, a.stated_text, a.stated_by, a.stated_on")
    for said in json.loads(stated.read_text()) if stated.is_file() else []:
        kind = said.get("kind", "deployment")
        if kind == "deployment":
            conn.execute("MATCH (a:Asset {kind: 'deploy'})-[:OF]->(:Service {name: $service}) WHERE a.name IN $apps "
                         "SET a.stated = $status, a.stated_text = $text, a.stated_by = $by, a.stated_on = $on", said)
        elif kind == "serves":
            done["statements"] += _serves(conn, said)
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


def _projects(snap: dict) -> list[dict]:
    """A Vercel project in the shape of an app: no machines; its latest production deployment stands for the release."""
    out = []
    for p in snap.get("projects", []):
        latest = p.get("production") or {}
        out.append({"name": p["name"], "kind": "project", "volumes": [], "secret_names": [], "machines": [],
                    "status": "paused" if p.get("paused") else (latest.get("state") or "no production deployment").lower(),
                    "env_names": p.get("env_names") or [], "built_from": p.get("built_from"), "commit": latest.get("commit"),
                    "last_release": {"at": latest.get("at"), "status": latest.get("state")} if latest else None,
                    "hostnames": sorted(d["name"] for d in p.get("domains") or [])})
    return out


def _vercel(conn, snap: dict, account: str) -> None:
    """What a Vercel read adds beyond an app: regions, the basis of each join, and the repository as running on the service."""
    how = provenance(snap)
    conn.execute("MATCH (c:Account {key: $key}) SET c.asked_domains = $domains",
                 {"key": account, "domains": (snap.get("asked") or {}).get("domains") or []})
    more, places = [], []
    for p in snap.get("projects", []):
        key, latest = f"{account}:{p['name']}", p.get("production") or {}
        more.append({"key": key, "branch": p.get("branch"), "built_from_basis": p.get("built_from_basis"), "paused": p.get("paused"),
                     "default_region": p.get("default_region"), "regions": latest.get("regions") or [], "source": latest.get("source"),
                     "dirty": latest.get("dirty"), "found_by": p.get("found_by") or []})
        places += [{"key": key, "region": f"{snap['cloud']}:{code}", "read": snap["read"], "basis": "a region of its latest production deployment",
                    "evidence": f"latest production deployment of the project {p['name']}: {how}"} for code in latest.get("regions") or []]
    _rows(conn, "UNWIND $rows AS r MATCH (d:Deployment {key: r.key}) SET d += r", more)
    # only a region the seed knows becomes an edge; any other stays in the deployment's own list of regions
    _rows(conn, "UNWIND $rows AS r MATCH (d:Deployment {key: r.key}), (g:Region {key: r.region}) "
                "MERGE (d)-[i:RUNS_IN]->(g) SET i.read = r.read, i.basis = r.basis, i.evidence = r.evidence", places)
    conn.execute("MATCH (:Account {key: $key})-[:RUNS]->(d:Deployment)-[b:BUILT_FROM]->(:Repo) "
                 "SET b.basis = d.built_from_basis, b.evidence = 'built from ' + d.built_from + ', per ' + d.built_from_basis + ': ' + $how",
                 {"key": account, "how": how})
    # a vercel.json names no project, so the declared deployment is joined to what runs through the repository
    conn.execute("MATCH (:Account {key: $key})-[:RUNS]->(d:Deployment)-[:BUILT_FROM]->(r:Repo), (a:Asset {kind: 'deploy'})-[:OF]->(:Service {name: $service}) "
                 "WHERE a.repo = r.name MERGE (a)-[o:OBSERVED_AS]->(d) "
                 "SET o.read = d.read, o.basis = 'by repository: the project is built from ' + d.built_from + ', per ' + d.built_from_basis",
                 {"key": account, "service": snap["service"]})
    conn.execute("MATCH (:Account {key: $key})-[:RUNS]->(d:Deployment), (a:Asset {kind: 'deploy'})-[:OF]->(:Service {name: $service}) "
                 "WHERE d.built_from IS NULL AND a.repo = d.name MERGE (a)-[o:OBSERVED_AS]->(d) "
                 "SET o.read = d.read, o.basis = 'by name only: the project has the name of the repository, and the account names no repository for it'",
                 {"key": account, "service": snap["service"]})
    # the repository runs on the service because the account shows it, whether or not any file in its code says so
    conn.execute("MATCH (c:Account {key: $key})-[:WITH]->(s:Service), (c)-[:RUNS]->(d:Deployment) "
                 "OPTIONAL MATCH (a:Asset)-[:OBSERVED_AS]->(d) OPTIONAL MATCH (d)-[:BUILT_FROM]->(b:Repo) "
                 "WITH s, d, collect(DISTINCT a.repo) + collect(DISTINCT b.name) AS names UNWIND names AS name "
                 "WITH DISTINCT s, d, name MATCH (r:Repo {name: name}) MERGE (r)-[x:RUNS_ON {app: d.name}]->(s) "
                 "SET x.basis = 'account read', x.status = d.status, x.read = d.read, x.evidence = 'the account shows the project ' + d.name + "
                 "CASE WHEN d.built_from IS NULL THEN ', which has the name of this repository and names no repository itself' "
                 "ELSE ', built from ' + d.built_from + ' per ' + d.built_from_basis END + ': ' + $how",
                 {"key": account, "how": how})


def _serves(conn, said: dict) -> int:
    """The owner says a domain is a repository. Tie each hostname of that zone to the repository as stated, and set it beside any read.

    Three cases, none resolved in favour of either side:
    a read agrees (the hostname leads to a project built from that repository): both are kept, and the edges the read made are
    marked as also stated; a read differs (the hostname leads to a project built from another repository or from none, or a read
    that was asked about the domain found no project): both are kept, and the stated edges carry what the read showed; no read:
    the statement alone carries the edges, and that the repository runs on the provider rests on it plus the DNS record.
    """
    quote = f"{said['by']} said on {said['on']}: \"{said['text']}\""
    rows = [dict(r) for r in conn.execute(
        "MATCH (c:Account)-[:HOLDS]->(z:Zone {name: $domain})-[:HAS_HOST]->(h:Host), (:Repo {name: $repo}), (c)-[:WITH]->(front:Service) "
        "OPTIONAL MATCH (h)-[:POINTS_TO]->(d:Deployment) OPTIONAL MATCH (d)<-[:RUNS]-(:Account)-[:WITH]->(on:Service) "
        "OPTIONAL MATCH (d)-[:BUILT_FROM]->(b:Repo) OPTIONAL MATCH (h)-[:POINTS_TO]->(s:Service) "
        "RETURN h.name AS host, h.target AS target, h.proxied AS proxied, h.read AS read, h.evidence AS dns, front.name AS front, "
        "d.name AS app, d.kind AS kind, d.evidence AS seen, on.name AS platform, collect(DISTINCT b.name) AS built, s.name AS service "
        "ORDER BY host", said)]
    asked = [dict(r) for r in conn.execute("MATCH (c:Account) WHERE $domain IN c.asked_domains RETURN c.service AS service, c.by AS by, c.read AS read", said)]
    ties, fronts, runs, agreed = [], [], {}, []
    for h in rows:
        if h["app"] and said["repo"] in h["built"]:
            check, note = "a read agrees", f"the account shows this name on the {h['kind']} {h['app']}, built from this repository ({h['seen']})"
            agreed.append({"host": h["host"], "app": h["app"], "front": h["front"], "platform": h["platform"]})
        elif h["app"]:
            other = f"built from {', '.join(sorted(h['built']))}" if h["built"] else "for which the account names no scanned repository"
            check, note = "a read differs", f"the account shows this name on the {h['kind']} {h['app']}, {other} ({h['seen']})"
        elif asked:
            check = "a read differs"
            note = "; ".join(f"the {a['service']} read found no project holding this domain ({a['by']}, read {a['read']})" for a in asked)
        else:
            check, note = "no read", "no account read ties this name to a repository"
        ties.append({"host": h["host"], "check": check, "note": note})
        if check == "a read agrees":
            continue
        fronts.append({"host": h["host"], "front": h["front"], "mode": "proxied" if h["proxied"] else "dns only", "read": h["read"],
                       "evidence": f"{h['dns']}; that this name is the repository is stated, not read: {quote}; {note}"})
        if platform := h["platform"] or h["service"]:
            runs.setdefault((platform, check, note if check == "a read differs" else None), []).append(h)
    edge = {"repo": said["repo"], "text": said["text"], "by": said["by"], "on": said["on"]}
    _rows(conn, "UNWIND $rows AS r MATCH (h:Host {name: r.host}), (repo:Repo {name: $repo}) MERGE (h)-[t:STATED_AS]->(repo) "
                "SET t.basis = 'stated', t.text = $text, t.by = $by, t.on = $on, t.check = r.check, t.note = r.note", ties, **edge)
    _rows(conn, "UNWIND $rows AS r MATCH (repo:Repo {name: $repo}), (s:Service {name: r.front}) MERGE (repo)-[f:FRONTED_BY {host: r.host}]->(s) "
                "SET f.mode = r.mode, f.read = r.read, f.basis = 'stated', f.stated_text = $text, f.stated_by = $by, f.stated_on = $on, f.evidence = r.evidence",
          fronts, **edge)
    _rows(conn, "UNWIND $rows AS r MATCH (repo:Repo {name: $repo})-[f:FRONTED_BY {host: r.host}]->(:Service {name: r.front}) "
                "SET f.stated_text = $text, f.stated_by = $by, f.stated_on = $on", agreed, **edge)
    _rows(conn, "UNWIND $rows AS r MATCH (repo:Repo {name: $repo})-[x:RUNS_ON {app: r.app}]->(:Service {name: r.platform}) "
                "SET x.stated_text = $text, x.stated_by = $by, x.stated_on = $on", agreed, **edge)
    stated_runs = []
    for (platform, check, note), hosts in sorted(runs.items(), key=lambda kv: kv[0][0]):
        names = ", ".join(h["host"] for h in hosts)
        points = "; ".join(sorted({f"the record for {h['host']} points at {h['target']} ({h['dns']})" for h in hosts if h["target"]}))
        rest = f"{note[0].upper()}{note[1:]}." if note else f"No {platform} account has been read."
        stated_runs.append({"platform": platform, "hosts": [h["host"] for h in hosts], "read": max(h["read"] for h in hosts),
                            "evidence": f"stated, not read: {quote}; {points or 'the names are ' + names}. {rest}"})
    _rows(conn, "UNWIND $rows AS r MATCH (repo:Repo {name: $repo}), (s:Service {name: r.platform}) MERGE (repo)-[x:RUNS_ON {basis: 'stated'}]->(s) "
                "SET x.hosts = r.hosts, x.read = r.read, x.stated_text = $text, x.stated_by = $by, x.stated_on = $on, x.evidence = r.evidence",
          stated_runs, **edge)
    return len(ties)


def _apps(conn, snap: dict, account: str, listed: list[dict]) -> int:
    how = provenance(snap)
    apps, places, stores = [], [], []
    for app in listed:
        key = f"{account}:{app['name']}"
        machines = app["machines"]
        built = sorted({m["built_from"] for m in machines if m.get("built_from")} | ({app["built_from"]} if app.get("built_from") else set()))
        commits = sorted({m["commit"] for m in machines if m.get("commit")} | ({app["commit"]} if app.get("commit") else set()))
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


def _aws(conn, snap: dict, account: str) -> int:
    """What an AWS read adds (account/aws.py): each bucket, stored in its region, and each of the account's own Bedrock
    inference profiles, which may serve a request in any of its destination regions. Each is a Deployment of the account,
    OF the service it belongs to. A profile named after a repository, in the region where that repository's code calls
    Bedrock, is joined to that use; a bucket no file names stays unjoined, and the queries say so."""
    how = provenance(snap)
    rows, stores, places = [], [], []
    for r in snap.get("resources", []):
        if r["type"] != "s3:bucket":
            continue
        key = f"{account}:s3:{r['name']}"
        rows.append({"key": key, "name": r["name"], "account": account, "kind": "bucket", "status": "listed", "read": snap["read"],
                     "service": "AWS", "arn": r["arn"], "region": r["region"], "machines": 0, "started": 0, "env_names": [], "secret_names": [],
                     "hostnames": [], "evidence": f"Resource Explorer, searched in {snap['asked']['explorer']}: {how}"})
        stores.append({"key": key, "cloud": "aws", "code": r["region"], "read": snap["read"],
                       "evidence": f"Resource Explorer lists the bucket {r['name']} in {r['region']}: {how}"})
    for p in snap.get("profiles", []):
        key = f"{account}:bedrock:{p['region']}:{p['name']}"
        rows.append({"key": key, "name": p["name"], "account": account, "kind": "inference profile", "status": (p.get("status") or "").lower(),
                     "read": snap["read"], "service": "Amazon Bedrock", "region": p["region"], "model": ", ".join(p.get("model") or []),
                     "description": p.get("description"), "destinations": p["destinations"], "machines": 0, "started": 0,
                     "env_names": [], "secret_names": [], "hostnames": [],
                     "evidence": f"Bedrock ListInferenceProfiles in {p['region']}: {how}"})
        places += [{"key": key, "cloud": "aws", "code": code, "read": snap["read"],
                    "basis": "a destination region of the inference profile: Bedrock may serve a request to it there",
                    "evidence": f"the profile {p['name']} lists {p.get('model') and p['model'][0] or 'its model'} in {code} "
                                f"(Bedrock ListInferenceProfiles in {p['region']}): {how}"} for code in p["destinations"]]
    _rows(conn, "UNWIND $rows AS r MATCH (c:Account {key: r.account}), (s:Service {name: r.service}) "
                "MERGE (d:Deployment {key: r.key}) SET d += r MERGE (c)-[:RUNS]->(d) MERGE (d)-[:OF]->(s)", rows)
    region = "MERGE (g:Region {key: r.cloud + ':' + r.code}) ON CREATE SET g.cloud = r.cloud, g.code = r.code "
    _rows(conn, "UNWIND $rows AS r MATCH (d:Deployment {key: r.key}) " + region +
          "MERGE (d)-[i:STORES_IN]->(g) SET i.read = r.read, i.evidence = r.evidence", stores)
    _rows(conn, "UNWIND $rows AS r MATCH (d:Deployment {key: r.key}) " + region +
          "MERGE (d)-[i:RUNS_IN]->(g) SET i.read = r.read, i.basis = r.basis, i.evidence = r.evidence", places)
    conn.execute("MATCH (:Account {key: $key})-[:RUNS]->(d:Deployment {kind: 'inference profile'})-[:OF]->(s:Service) "
                 "MATCH (a:Asset)-[:OF]->(s), (a)-[:IN]->(g:Region) WHERE a.repo = d.name AND g.key = 'aws:' + d.region "
                 "MERGE (a)-[o:OBSERVED_AS]->(d) SET o.read = d.read, o.basis = $basis",
                 {"key": account, "basis": "by name: the account's inference profile is named after the repository, in the region its code calls"})
    return len(rows)


# What a zone's own records name, by the relationship each kind is written as: who receives its mail (MX), who may
# send it (the domains an SPF record includes), who may issue its certificates (CAA). None of it is in the code.
ZONE_NAMES = {"mail": ("RECEIVES_MAIL_AT", "MX record"), "senders": ("SENDS_MAIL_VIA", "SPF include"),
              "issuers": ("CERTIFICATES_FROM", "CAA record")}


def _zone_names(conn, zones: list[dict], seed, how: str) -> None:
    """Join each zone to the services its records name, when the seed knows the hostname, and to the registry of its ending.

    A hostname a record names can carry a region code, as one written in code can (`feedback-smtp.eu-west-1.amazonses.com`):
    the seed's cloud patterns read it the same way, and the zone is joined to that region for that service and that kind
    of record (NAMES_IN). Only the names that carry a code are placed by it: an SPF include of `amazonses.com` names the
    service and no region. This is the zone's own record, as the account read gave it, not what a resolver answered.
    """
    placed: list[dict] = []
    for key, (rel, what) in ZONE_NAMES.items():  # relationship types cannot be parameters; ZONE_NAMES is a fixed table
        joined: dict[tuple[str, str], list[str]] = {}
        for z in zones:
            for host in z[key]:
                if svc := seed.by_host(host):
                    joined.setdefault((z["name"], svc.name), []).append(host)
        read = {z["name"]: z["read"] for z in zones}
        _rows(conn, f"UNWIND $rows AS r MATCH (z:Zone {{name: r.zone}}), (s:Service {{name: r.service}}) "
                    f"MERGE (z)-[n:{rel}]->(s) SET n.names = r.names, n.read = r.read, n.evidence = r.evidence",
              [{"zone": zone, "service": service, "names": sorted(hosts), "read": read[zone],
                "evidence": f"{what}{'s' if len(hosts) > 1 else ''} in the zone {zone} naming {', '.join(sorted(hosts))}: {how}"}
               for (zone, service), hosts in sorted(joined.items())])
        for (zone, service), hosts in sorted(joined.items()):
            cloud = seed.clouds.get(seed.services[service].cloud or "")
            by_code: dict[str, list[str]] = {}
            for host in sorted(hosts):
                if cloud and (code := cloud.region_in_host(host)):
                    by_code.setdefault(code, []).append(host)
            placed += [{"zone": zone, "service": service, "rel": rel, "cloud": cloud.name, "code": code, "names": named, "read": read[zone],
                        "basis": f"region written in the hostname the zone's {what} names",
                        "evidence": f"{what}{'s' if len(named) > 1 else ''} in the zone {zone} naming {', '.join(named)}: {how}"}
                       for code, named in sorted(by_code.items())]
    # A region code with no row in the seed table still becomes a Region, as one found in code does; it just has no place.
    _rows(conn, "UNWIND $rows AS r MATCH (z:Zone {name: r.zone}) "
                "MERGE (g:Region {key: r.cloud + ':' + r.code}) ON CREATE SET g.cloud = r.cloud, g.code = r.code "
                "MERGE (z)-[i:NAMES_IN {service: r.service, rel: r.rel}]->(g) "
                "SET i.names = r.names, i.read = r.read, i.basis = r.basis, i.evidence = r.evidence", placed)
    _rows(conn, "UNWIND $rows AS r MATCH (z:Zone {name: r.zone}), (s:Service {name: r.registry}) "
                "MERGE (z)-[n:NAMED_UNDER]->(s) SET n.source = r.source",
          [{"zone": z["name"], "registry": registry, "source": seed.endings[ending_of(z["name"])]["source"]}
           for z in zones if (registry := seed.registry_of(z["name"]))])


def _hosts(conn, snap: dict, account: str, seed) -> int:
    """Hostnames a DNS account holds, each joined to what it leads to when something read says so."""
    how = provenance(snap)
    deployments = [dict(d) for d in conn.execute("MATCH (d:Deployment) RETURN d.key AS key, d.name AS name, d.hostnames AS hostnames, d.account AS account, d.kind AS kind")]
    by_host = {h: d["key"] for d in deployments for h in d["hostnames"] or []}
    projects = {d["key"] for d in deployments if d["kind"] == "project"}
    by_fly = {d["name"] + ".fly.dev": d["key"] for d in deployments if d["account"].startswith("fly:")}
    zones, hosts, to_app, to_service = [], {}, [], []
    for zone in snap["zones"]:
        records = zone["records"]
        zones.append({"name": zone["name"], "account": account, "status": zone.get("status"), "read": snap["read"],
                      "mail": sorted({r["target"] for r in records if r["type"] == "MX" and r.get("target")}),
                      "senders": sorted({d for r in records for d in r.get("spf_includes", [])}),
                      "issuers": sorted({r["issuer"] for r in records if r["type"] == "CAA" and r.get("issuer")}),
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
        elif h["name"] in by_host and by_host[h["name"]] in projects:
            to_app.append({"host": h["name"], "key": by_host[h["name"]], "basis": "the project lists this name as a domain" +
                           (f", and its record points at {h['target']}" if h["target"] else "")})
        elif h["name"] in by_host:
            to_app.append({"host": h["name"], "key": by_host[h["name"]], "basis": "the app holds a certificate for this name"})
        elif h["target"] and seed is not None and (svc := seed.by_host(h["target"])):
            to_service.append({"host": h["name"], "service": svc.name, "basis": f"its record points at {h['target']}"})
    _rows(conn, "UNWIND $rows AS r MATCH (c:Account {key: r.account}) MERGE (z:Zone {name: r.name}) SET z += r MERGE (c)-[:HOLDS]->(z)", zones)
    if seed is not None:
        _zone_names(conn, zones, seed, how)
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
