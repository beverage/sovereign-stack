"""Draw one what-if answer as a graph: what breaks if an organisation goes dark, and why.

Reads stack.rl read-only and writes one self-contained HTML page (blast.html). The page shows, for
any organisation the scanned code reaches, the same answer `queries.py --only what-if` prints:
repository -> feature -> the service the code names -> the hops behind it -> the organisation, with
the files that sit behind through imports, the repositories that call in from outside, and the open
questions on the path. Beside what the code declares it draws what an account read observed in front
of a repository (a hostname that leads to an app the repository deploys). The page can be read one
workspace at a time: it carries the workspaces the store holds (workspaces.py) and filters by them, and
a call from one workspace into another is drawn as a crossing with the other's name. Nothing on the page is
typed in by hand: every bar, band and label comes from a query below, most of them the very queries
the command line runs.
"""
from __future__ import annotations

import argparse
import datetime
import json
from pathlib import Path

import relate

import queries as Q
import workspaces

HERE = Path(__file__).resolve().parent

# One row per file, use and chain: the detail behind query 2's counts.
DETAIL = Q.REACH + f"""
MATCH p = (s)-{Q.HOPS}->{{0,3}}(t:Service)-[b:OPERATED_BY]->(o:Org)
WHERE (o.name = $org OR EXISTS {{ (o)-[own:ACQUIRED_BY WHERE {Q.DATED.format(q='own')}]->{{1,3}}(:Org {{name: $org}}) }})
RETURN repo.name AS repo, feat.name AS feature, f.path AS file, u.via AS via, u.evidence AS evidence, u.basis AS basis,
       u.confidence AS confidence, u.alt_local AS alt_local, coalesce(u.mode, 'call') AS mode, u.mode_basis AS mode_basis,
       u.candidate AS candidate,
       [n IN nodes(p) | n.name] AS chain, [r IN relationships(p) | type(r)] AS rels,
       [r IN relationships(p) | r.source] AS sources, [r IN relationships(p) | r.as_of] AS dates, [r IN relationships(p) | r.note] AS notes, b.role AS role
ORDER BY repo, feature, file, via
"""

# What an account read shows in front of a repository, one row per hostname: the rows Q.WHAT_IF_FRONTS
# prints, with the service, the date of the read, why the hostname leads to the app, and the sources
# of the hops behind the service. None of this is in the code, so it never adds to a file count.
FRONTS = f"""
MATCH (repo:Repo)-[f:FRONTED_BY]->(s:Service)
MATCH p = (s)-{Q.HOPS}->{{0,3}}(t:Service)-[b:OPERATED_BY]->(o:Org)
WHERE (o.name = $org OR EXISTS {{ (o)-[own:ACQUIRED_BY WHERE {Q.DATED.format(q='own')}]->{{1,3}}(:Org {{name: $org}}) }})
OPTIONAL MATCH (h:Host {{name: f.host}})-[pt:POINTS_TO]->(d) WHERE d.name = f.app
RETURN repo.name AS repo, s.name AS service, f.host AS host, f.mode AS mode, f.app AS app, f.read AS read, f.evidence AS evidence,
       min(pt.basis) AS basis, [n IN nodes(p) | n.name] AS chain, [r IN relationships(p) | type(r)] AS rels,
       [r IN relationships(p) | r.source] AS sources, [r IN relationships(p) | r.as_of] AS dates, [r IN relationships(p) | r.note] AS notes, b.role AS role
ORDER BY repo, host
"""

# Where a repository is deployed: query 2's own rows, with what each hop behind the host is and where
# that was read, so a chain no file is on can still say "is operated by" rather than guess.
_HOPS = ("[r IN relationships(p) | type(r)] AS rels, [r IN relationships(p) | r.source] AS sources, "
         "[r IN relationships(p) | r.as_of] AS dates, [r IN relationships(p) | r.note] AS notes, last(relationships(p)).role AS role")
DEPLOYS = Q.WHAT_IF_DEPLOYS.replace("d.detail AS detail", "d.detail AS detail, " + _HOPS)
assert DEPLOYS != Q.WHAT_IF_DEPLOYS, "queries.WHAT_IF_DEPLOYS no longer returns d.detail: add the hop columns here another way"

# Every organisation something reaches: by a file, by a deployment, by a region a repository names,
# or by a hostname an account read found in front of a repository.
TARGETS = f"""
MATCH (o:Org) WHERE
  EXISTS {{ (:File)-[:USES]->(:Service {{kind: 'hosted'}})-{Q.HOPS}->{{0,3}}(:Service)-[:OPERATED_BY]->(o) }}
  OR EXISTS {{ (:Repo)-[:DEPLOYS_TO]->(:Service)-{Q.HOPS}->{{0,3}}(:Service)-[:OPERATED_BY]->(o) }}
  OR EXISTS {{ (:Repo)-[:FRONTED_BY]->(:Service)-{Q.HOPS}->{{0,3}}(:Service)-[:OPERATED_BY]->(o) }}
  OR EXISTS {{ (:Org)-[:ACQUIRED_BY]->(o) }}
RETURN o.name AS name ORDER BY name
"""

ORGS = """
MATCH (o:Org)
RETURN o.name AS name, o.entity AS entity, o.incorporated_in AS incorporated_in, o.located_in AS located_in,
       o.location_kind AS location_kind, o.source AS source, o.as_of AS as_of, o.eu_entity AS eu_entity,
       o.eu_entity_located_in AS eu_in, o.eu_contract_law AS eu_law
"""

ACQUIRED = "MATCH (a:Org)-[q:ACQUIRED_BY]->(b:Org) RETURN a.name AS org, b.name AS by, q.date AS date, q.source AS source"

SERVICES = """
MATCH (s:Service) OPTIONAL MATCH (s)-[b:OPERATED_BY]->(o:Org)
RETURN s.name AS name, s.kind AS kind, collect(o.name + CASE WHEN b.role <> 'operator' THEN ' (' + b.role + ')' ELSE '' END) AS operators
"""

# What is not known, and what it is about. A region question is about one repository's use of one service.
QUESTIONS = """
MATCH (q:Question)-[:ABOUT]->(t)
OPTIONAL MATCH (t)-[:OF]->(s:Service)
OPTIONAL MATCH (f:Fact)-[:ANSWERS]->(q)
RETURN q.id AS id, q.kind AS kind, q.status AS status, q.text AS text, q.repo AS repo, q.subject AS subject, q.looks AS looks,
       labels(t)[0] AS about, coalesce(s.name, t.name) AS name,
       collect(f.value + ' | ' + f.evidence + ' | ' + f.quote + ' | ' + f.by + ', ' + f.as_of) AS facts
ORDER BY toInteger(substring(q.id, 1))
"""


# Lines of a project's own prose the agent recorded (memory says), shown beside the files they are about.
DOCUMENTS = """
MATCH (d:Fact {kind: 'document'})-[:ABOUT]->(r:Repo)
RETURN d.id AS id, r.name AS repo, d.names AS names, d.evidence AS evidence, d.quote AS quote, d.setting AS setting
ORDER BY repo, toInteger(substring(d.id, 1))
"""


def build(store: Path, as_of: str) -> dict:
    conn = relate.connect(str(store), read_only=True)
    try:
        return _build(conn, as_of)
    finally:  # serve.py reads a store again and again: a read that fails must not leave it open
        conn.close()


def _build(conn, as_of: str) -> dict:
    rows = lambda cypher, **p: [dict(r) for r in conn.execute(cypher, p)]
    seen = workspaces.overview(conn)  # which workspace holds what, and the calls that cross between them
    answers = {}
    for target in [r["name"] for r in rows(TARGETS)]:
        p = {"org": target, "as_of": as_of, "repo": None}
        answer = {
            "rows": rows(DETAIL, org=target, as_of=as_of),
            "behind": rows(Q.BEHIND, **p),
            "across": rows(Q.ACROSS, **p),
            "longest": rows(Q.LONGEST, **p),
            "deploys": rows(DEPLOYS, **p),
            "regions": rows(Q.WHAT_IF_REGIONS, **p),
            "fronts": rows(FRONTS, org=target, as_of=as_of),
            "aside": rows(Q.ASIDE, **p),
        }
        if answer["rows"] or answer["deploys"] or answer["regions"] or answer["fronts"]:
            if answer["rows"]:
                answer["aside"] += rows(Q.ASIDE_CALLS, **p)
                # the longest chain that starts in each workspace, as `queries.py --workspace` prints it
                answer["longest_in"] = {w["key"]: rows(Q.IN_WORKSPACE[Q.LONGEST], **p, repos=w["repos"]) for w in seen["workspaces"]}
            else:  # the command line prints none of these when no file reaches the organisation
                answer["behind"], answer["across"], answer["longest"] = [], [], []
            answers[target] = answer
    data = {
        "as_of": as_of,
        "built": datetime.date.today().isoformat(),
        "eu": Q.EU,
        "answers": answers,
        "orgs": {r["name"]: r for r in rows(ORGS)},
        "acquired": rows(ACQUIRED),
        "services": {r["name"]: r for r in rows(SERVICES)},
        "questions": rows(QUESTIONS),
        "documents": rows(DOCUMENTS),
        "repos": [r["name"] for r in rows("MATCH (r:Repo) RETURN r.name AS name ORDER BY name")],
        "workspaces": seen,
    }
    return data


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--store", type=Path, default=HERE / "stack.rl")
    ap.add_argument("--as-of", default=datetime.date.today().isoformat(), metavar="YYYY-MM-DD",
                    help="follow ownership as it stood on this date (default: today)")
    ap.add_argument("--out", type=Path, default=HERE / "blast.html")
    args = ap.parse_args()
    data = build(args.store, args.as_of)
    template = (HERE / "blast.template.html").read_text(encoding="utf-8")
    page = template.replace("/*DATA*/null", json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"))
    args.out.write_text(page, encoding="utf-8")
    print(f"wrote {args.out.name} ({args.out.stat().st_size // 1024} KB): {len(data['answers'])} organisations, "
          f"{sum(len(a['rows']) for a in data['answers'].values())} chain rows, "
          f"{sum(len(a['fronts']) for a in data['answers'].values())} hostnames in front, {len(data['questions'])} questions, "
          f"{len(data['workspaces']['workspaces'])} workspaces")


if __name__ == "__main__":
    main()
