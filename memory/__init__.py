"""The agent's memory, kept in the graph: what is not known, what was found, and where it already looked.

Three kinds of thing are remembered, each a node beside the code and provider graph:

    (:Question)  something the scan or the agent could not answer, open until a fact closes it
    (:Fact)      an answer with its evidence: a quoted line in a scanned file, or a quoted sentence on a page;
                 or (kind 'document') a line of the project's own prose that names a dependency and answers
                 no question: what the documents say, shown beside what the code shows, changing neither
    (:Look)      a place the agent searched and found nothing, so the next run does not search it again

Everything is first written to memory/journal.jsonl and then applied to the store. A scan rebuilds the
store from scratch and replays the journal, so the memory survives rebuilds and needs no model and no
keys to reproduce. A fact changes the graph only after code has checked its evidence: the quoted text
must be on the named line of the scanned file, and the value must come from the seed table's own
vocabulary. The model chooses where to look; it does not get to assert.
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

from scan.seed import Seed

ROOT = Path(__file__).resolve().parent.parent
JOURNAL = Path(__file__).resolve().parent / "journal.jsonl"
REPOS = ROOT / "demo-repos"
HOPS = "[:ROUTES_TO|SERVES|HOSTED_ON]"
KINDS = ("region", "operator", "incorporation", "open")
SAFE_ENV_SUFFIXES = (".example", ".sample", ".template", ".dist")
# Files a repository carries that are not about the project itself: vendored packages and agent skills.
NOT_THE_PROJECT = ("node_modules/", ".claude/skills/", "vendor/", "site-packages/", ".venv/")
CONSTRAINTS = {"Question": "id", "Fact": "id", "Look": "id"}
# How a line of prose names a cloud. Used only to accept a region the line itself ties to that cloud.
CLOUD_WORDS = {"aws": r"\baws\b|amazon", "gcp": r"\bgcp\b|google cloud", "fly": r"\bfly(\.io)?\b", "vercel": r"\bvercel\b"}

# What the scan itself knows it does not know. Each row opens one question.
OPENERS = {
    "region": ("""
        MATCH (r:Repo)-[:HAS_ASSET]->(a:Asset)-[:OF]->(s:Service)
        WHERE NOT EXISTS { (a)-[:IN]->(:Region) }
          AND (a.kind = 'deploy' OR EXISTS {
                (f:File {repo: a.repo})-[u:USES]->(s) WHERE NOT f.test AND NOT f.probe
                  AND NOT EXISTS { (:File {repo: a.repo})-[c:CALLS]->(:Repo) WHERE c.via = u.via } })
        RETURN 'region:' + a.key AS key, 'Asset' AS label, a.key AS about, r.name AS repo, s.name AS subject
        ORDER BY key""",
        "Where does {subject} run for {repo}? No region is written in the code or config the scan reads."),
    "incorporation": (f"""
        MATCH (o:Org {{incorporated_in: 'unknown'}})
        WHERE EXISTS {{ (:Asset)-[:OF]->(:Service)-{HOPS}->{{0,3}}(:Service)-[:OPERATED_BY]->(o) }}
        RETURN 'incorporation:' + o.name AS key, 'Org' AS label, o.name AS about, null AS repo, o.name AS subject
        ORDER BY key""",
        "Where is {subject} incorporated? The pages read for the seed table do not say."),
    "operator": ("""
        MATCH (f:File)-[u:USES]->(:Service {kind: 'unknown'}) WHERE NOT f.test AND NOT f.probe
        RETURN DISTINCT 'operator:' + f.repo + ':' + u.via AS key, 'Repo' AS label, f.repo AS about,
               f.repo AS repo, u.via AS subject
        ORDER BY key""",
        "Who runs what `{subject}` points at in {repo}? The scan found the setting but no evidence of who is behind it."),
}
ABOUT_KEY = {"Asset": "key", "Org": "name", "Repo": "name", "Service": "name"}


class Refused(Exception):
    """A write the checks did not let through. The message says what to fix."""


# ---- the journal

def read_journal(path: Path = JOURNAL) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def append(entry: dict, path: Path = JOURNAL) -> dict:
    path.parent.mkdir(exist_ok=True)
    with path.open("a", encoding="utf-8") as out:
        out.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")
    return entry


def _next_id(entries: list[dict], op: str, prefix: str) -> str:
    """One past the highest of its kind: a journal with entries taken out (a connector disconnected) has gaps."""
    used = [int(e["id"][len(prefix):]) for e in entries
            if e["op"] == op and str(e.get("id", "")).startswith(prefix) and e["id"][len(prefix):].isdigit()]
    return f"{prefix}{1 + max(used, default=0)}"


# ---- opening questions

def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60]


def wanted(conn, seed: Seed) -> list[dict]:
    """Every question the scan and the seed table raise against the store as it stands."""
    out = []
    for kind, (cypher, text) in OPENERS.items():
        for r in conn.execute(cypher):
            out.append({"key": r["key"], "kind": kind, "label": r["label"], "about": r["about"], "repo": r["repo"],
                        "subject": r["subject"], "text": text.format(subject=r["subject"], repo=r["repo"]), "by": "scan"})
    for q in seed.questions:
        label, about = next((lab, q[k]) for k, lab in (("about_service", "Service"), ("about_org", "Org")) if q.get(k))
        out.append({"key": "open:" + _slug(q["text"]), "kind": "open", "label": label, "about": about, "repo": None,
                    "subject": about, "text": q["text"], "by": "seed", "on": q.get("opened")})
    return out


def write_question(conn, q: dict, status: str = "open") -> None:
    conn.execute(
        f"MERGE (q:Question {{id: $id}}) SET q.key = $key, q.kind = $kind, q.text = $text, q.status = $status, "
        f"q.opened = $on, q.opened_by = $by, q.repo = $repo, q.subject = $subject, q.looks = 0 "
        f"WITH q MATCH (t:{q['label']} {{{ABOUT_KEY[q['label']]}: $about}}) MERGE (q)-[:ABOUT]->(t)", {**q, "status": status})


def sync(conn, seed: Seed, today: str | None = None, journal: Path = JOURNAL) -> dict:
    """After a scan: open what is unknown, then replay everything the agent has written. Returns counts."""
    today = today or date.today().isoformat()
    for label, prop in CONSTRAINTS.items():
        conn.execute(f"CREATE CONSTRAINT {label.lower()}_{prop} IF NOT EXISTS FOR (n:{label}) REQUIRE n.{prop} IS UNIQUE")
    entries = read_journal(journal)
    opened = {e["key"]: e for e in entries if e["op"] == "open"}
    now = wanted(conn, seed)
    for q in now:
        if q["key"] not in opened:
            entry = {"op": "open", "id": _next_id(entries, "open", "q"), "on": q.get("on") or today,
                     **{k: q[k] for k in ("key", "kind", "label", "about", "repo", "subject", "text", "by")}}
            entries.append(append(entry, journal))
            opened[q["key"]] = entry
    raised = {q["key"] for q in now}
    for e in opened.values():
        # A question the scan no longer raises was settled by the scan itself (a new reader, a new seed row).
        write_question(conn, e, "open" if e["key"] in raised or e["by"] == "agent" else "settled by the scan")
    counts = {"questions": len(opened), "facts": 0, "looks": 0, "documents": 0, "skipped": []}
    for e in entries:
        try:
            if e["op"] == "fact":
                apply_fact(conn, e)
                counts["facts"] += 1
            elif e["op"] == "look":
                apply_look(conn, e)
                counts["looks"] += 1
            elif e["op"] == "says":
                apply_says(conn, e)
                counts["documents"] += 1
        except Refused as why:
            counts["skipped"].append(f"{e['id']}: {why}")
    counts["open"] = next(iter(conn.execute("MATCH (q:Question {status: 'open'}) RETURN count(q) AS n")))["n"]
    return counts


# ---- evidence

def _squash(text: str) -> str:
    return " ".join(text.split())


COMMENT_LEAD = re.compile(r"^\s*(?://+|#+|--|;+|\*+|/\*+|<!--)\s?")


def check_repo_evidence(repo: str, file: str, line: int, quote: str, repos: Path = REPOS) -> str:
    """The quoted text must be on that line of that file in the scanned snapshot (or run on from it).

    Returns the text that was checked. The file is read as data; real environment files are refused.
    """
    root = (repos / repo).resolve()
    if not root.is_dir() and repos == REPOS:
        # a constructed example is scanned from fixtures/<set>/<name>; a name two sets share is not resolved
        among = [p.resolve() for p in sorted((ROOT / "fixtures").glob(f"*/{repo}")) if p.is_dir()] if "/" not in repo and not repo.startswith(".") else []
        root, repos = (among[0], among[0].parent) if len(among) == 1 else (root, repos)
    if not root.is_dir() or root.parent != repos.resolve():
        raise Refused(f"no scanned repository named {repo!r}")
    path = root / file
    if path.is_symlink() or not path.resolve().is_relative_to(root) or not path.is_file():
        raise Refused(f"{file} is not a file inside {repo}")
    if any(part in f"/{file}" for part in ("/" + n for n in NOT_THE_PROJECT)):
        raise Refused(f"{file} is vendored material, not a statement about this project")
    name = path.name.lower()
    if (name == ".env" or name.startswith(".env.")) and not name.endswith(SAFE_ENV_SUFFIXES):
        raise Refused("real environment files are never read; quote the .env.example instead")
    if len(_squash(quote)) < 6:
        raise Refused("the quote is too short to be evidence (six characters at least)")
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    if not 1 <= line <= len(lines):
        raise Refused(f"{file} has {len(lines)} lines; there is no line {line}")
    window = _squash(" ".join(lines[line - 1:line + 2]))
    # a sentence that wraps across comment lines is quoted as it reads, without the markers that start each line
    prose = _squash(" ".join(COMMENT_LEAD.sub("", x) for x in lines[line - 1:line + 2]))
    if _squash(quote) in window:
        return window
    if _squash(quote) in prose:
        return prose
    raise Refused(f"the quote is not on {file}:{line}. That line reads: {_squash(lines[line - 1])[:160]!r}")


def check(conn, seed: Seed, question: dict, value: dict, evidence: dict, repos: Path = REPOS) -> tuple[dict, bool]:
    """Check a proposed fact against its question's kind. Returns the cleaned value and whether it is checked."""
    kind = question["kind"]
    quote = evidence.get("quote") or ""
    if evidence["kind"] == "web":
        if not re.match(r"https?://\S+$", evidence.get("url") or "") or len(_squash(quote)) < 12:
            raise Refused("a page as evidence needs --url and the sentence that says it, quoted")
        if kind in ("region", "operator"):
            raise Refused(f"a {kind} fact must be evidenced in the scanned repository (--repo --file --line --quote)")
        checked, window = False, quote
    else:
        if question["repo"] and evidence["repo"] != question["repo"]:
            raise Refused(f"this question is about {question['repo']}; the evidence must come from that repository")
        window, checked = check_repo_evidence(evidence["repo"], evidence["file"], int(evidence["line"]), quote, repos), True

    if value.get("moot"):
        # The question's premise does not hold (the service is not used hosted, the setting is dead).
        # It needs a checked line from the repository, closes the question and changes nothing else.
        if not checked:
            raise Refused("closing a question as moot needs a line from the repository that shows why")
        return {"moot": value["moot"]}, True
    if kind == "region" and value.get("place") and not value.get("code"):
        return _region_by_place(seed, question["subject"], value, quote, window), checked
    if kind == "region":
        cloud, code = value.get("cloud"), value.get("code")
        if cloud not in seed.clouds:
            raise Refused(f"cloud must be one of {sorted(seed.clouds)}")
        if not code or not seed.clouds[cloud].region.fullmatch(code):
            raise Refused(f"{code!r} is not shaped like a {cloud} region code")
        if code not in quote:
            raise Refused("the quote must contain the region code itself")
        service = question["subject"]
        reach = {service} | seed.downstream(service)
        in_seed = any(seed.services[s].cloud == cloud for s in reach if s in seed.services)
        if not in_seed and not re.search(CLOUD_WORDS.get(cloud, "$^"), window, re.IGNORECASE):
            raise Refused(f"nothing ties {service} to {cloud}: the seed table has no such hop and the quoted line does not name {cloud}")
        if service not in {s.name for s in seed.mentioned(window)}:
            raise Refused(_not_named(seed, service))
        return {"cloud": cloud, "code": code}, checked
    if kind == "operator":
        if value.get("own"):
            # The setting points at the project's own app, not at a provider. Closes the question, changes no edge.
            return {"own": value["own"]}, checked
        service = value.get("service")
        if service not in seed.services:
            raise Refused(f"{service!r} is not a service in the seed table; a new provider needs a seed row with a source")
        if service not in {s.name for s in seed.mentioned(window)}:
            raise Refused(_not_named(seed, service))
        return {"service": service}, checked
    if kind == "incorporation":
        country = (value.get("country") or "").upper()
        if not re.fullmatch(r"[A-Z]{2}", country):
            raise Refused("country must be a two-letter ISO code, e.g. --value country=US")
        return {"country": country, **({"state": value["state"]} if value.get("state") else {})}, checked
    if not value.get("answer"):
        raise Refused("an open question takes --value answer='...'")
    return {"answer": value["answer"]}, checked


def _region_by_place(seed: Seed, service: str, value: dict, quote: str, window: str) -> dict:
    """A line that names a place, not a code ("Supabase in Paris"): accepted when the seed table ties the service
    to clouds of which exactly one region stands in that place. The code is then the seed's, not the line's."""
    place = value["place"]
    if place not in {p["name"] for p in seed.places}:
        raise Refused(f"{place!r} is not in the seed's place table; a place is accepted only where the seed places a region")
    if not re.search(rf"\b{re.escape(place)}\b", quote):
        raise Refused("the quote must name the place itself")
    if service not in {s.name for s in seed.mentioned(window)}:
        raise Refused(_not_named(seed, service))
    reach = {service} | seed.downstream(service)
    clouds = {seed.services[s].cloud for s in reach if s in seed.services and seed.services[s].cloud}
    if value.get("cloud"):
        clouds &= {value["cloud"]}
    at = [r for r in seed.regions if r["place"] == place and r["cloud"] in clouds]
    if not at:
        raise Refused(f"the seed table ties {service} to {', '.join(sorted(clouds)) or 'no cloud'}, and none of them has a region in {place}")
    if len(at) > 1:
        raise Refused(f"{place} holds more than one region {service} could run in ({', '.join(r['cloud'] + ' ' + r['code'] for r in at)}): "
                      "a line that names the code settles it, or give --value cloud=")
    return {"cloud": at[0]["cloud"], "code": at[0]["code"], "place": place}


def check_says(conn, seed: Seed, evidence: dict, setting: str | None = None, repos: Path = REPOS) -> dict:
    """A line of the project's own prose about its dependencies. It must be on that line, name a provider the seed
    table knows, at least one of which the repository uses; a setting, when given, must be written there too."""
    window = check_repo_evidence(evidence["repo"], evidence["file"], int(evidence["line"]), evidence["quote"], repos)
    names = sorted(s.name for s in seed.mentioned(evidence["quote"]))
    if not names:
        raise Refused("the quote names no provider the seed table knows. A document fact names one, in the quoted words themselves")
    used = {r["name"] for r in conn.execute(
        "MATCH (f:File {repo: $repo})-[:USES]->(s:Service) WHERE s.name IN $names AND NOT f.test AND NOT f.probe "
        "RETURN DISTINCT s.name AS name", {"repo": evidence["repo"], "names": names})}
    if not used:
        raise Refused(f"{evidence['repo']} uses none of {', '.join(names)} in its code; a document fact is about a dependency the project has")
    if setting and not re.search(rf"\b{re.escape(setting)}\b", window):
        raise Refused(f"{setting} is not written on {evidence['file']}:{evidence['line']} or the two lines after it")
    return {"names": names, "setting": setting}


def _not_named(seed: Seed, service: str) -> str:
    svc = seed.services[service]
    known = [m.pattern for m in svc.mentions] + list(svc.hosts)
    return (f"the quoted line (with the two after it) does not name {service}. The seed table recognises it by: "
            f"{'; '.join(known) or 'nothing yet'}. A line that only implies it is not evidence; another line may say it outright")


def _evidence_text(e: dict) -> str:
    ev = e["evidence"]
    return ev["url"] if ev["kind"] == "web" else f"{ev['repo']} {ev['file']}:{ev['line']}"


def apply_fact(conn, e: dict) -> None:
    """Put a journalled fact in the graph. Only a checked fact changes anything outside the memory nodes."""
    q = next(iter(conn.execute("MATCH (q:Question {id: $id}) RETURN q.kind AS kind, q.repo AS repo, q.subject AS subject",
                               {"id": e["question"]})), None)
    if q is None:
        raise Refused(f"no question {e['question']}")
    status = "closed" if e["checked"] else "answered, not re-checked"
    conn.execute(
        "MATCH (q:Question {id: $question}) MERGE (f:Fact {id: $id}) "
        "SET f.kind = q.kind, f.value = $shown, f.quote = $quote, f.evidence = $evidence, f.source_kind = $source_kind, "
        "    f.checked = $checked, f.by = $by, f.as_of = $on, f.learned_in = $learned_in "
        "MERGE (f)-[:ANSWERS]->(q) SET q.status = $status, q.closed = $on "
        "WITH f, q MATCH (q)-[:ABOUT]->(t) MERGE (f)-[:ABOUT]->(t)",
        {"question": e["question"], "id": e["id"], "shown": ", ".join(f"{k}={v}" for k, v in e["value"].items()),
         "quote": e["evidence"]["quote"], "evidence": _evidence_text(e), "source_kind": e["evidence"]["kind"],
         "checked": e["checked"], "by": e["by"], "on": e["on"], "status": status,
         "learned_in": e["evidence"].get("repo") or q["repo"]})
    if not e["checked"]:
        return
    basis = f"found by the agent ({e['id']}); the quoted line was checked against the file"
    if q["kind"] == "region":
        v = e["value"]
        if v.get("place"):
            basis += f"; it names {v['place']}, and {v['code']} is the one {v['cloud']} region there in the seed table"
        conn.execute(
            "MATCH (:Question {id: $question})-[:ABOUT]->(a:Asset) "
            "MERGE (g:Region {key: $cloud + ':' + $code}) ON CREATE SET g.cloud = $cloud, g.code = $code "
            "MERGE (a)-[i:IN]->(g) SET i.evidence = $evidence, i.text = $quote, i.basis = $basis, i.confidence = 'agent'",
            {"question": e["question"], "cloud": v["cloud"], "code": v["code"], "quote": e["evidence"]["quote"], "basis": basis,
             "evidence": f"{e['evidence']['file']}:{e['evidence']['line']}"})
    elif q["kind"] == "operator" and e["value"].get("service"):
        conn.execute(
            "MATCH (f:File {repo: $repo})-[u:USES {via: $via}]->(:Service {kind: 'unknown'}), (s:Service {name: $service}) "
            "MERGE (f)-[n:USES {via: $via}]->(s) "
            "SET n.direct = u.direct, n.evidence = u.evidence, n.alt_local = u.alt_local, n.basis = $basis, n.confidence = 'agent', "
            "    n.mode = u.mode, n.mode_basis = u.mode_basis "
            "DELETE u",
            {"repo": q["repo"], "via": q["subject"], "service": e["value"]["service"],
             "basis": f"{basis}: {e['evidence']['file']}:{e['evidence']['line']}"})


def apply_says(conn, e: dict) -> None:
    """Put a journalled document fact in the graph: the line, the repository, the services it names. Nothing else moves."""
    ev = e["evidence"]
    if not next(iter(conn.execute("MATCH (r:Repo {name: $repo}) RETURN count(r) AS n", {"repo": ev["repo"]})))["n"]:
        raise Refused(f"{ev['repo']} is not scanned in this store")
    conn.execute(
        "MERGE (f:Fact {id: $id}) "
        "SET f.kind = 'document', f.value = $names, f.quote = $quote, f.evidence = $evidence, f.source_kind = 'repo', "
        "    f.checked = true, f.by = $by, f.as_of = $on, f.learned_in = $repo, f.setting = $setting, f.names = $names_list "
        "WITH f MATCH (r:Repo {name: $repo}) MERGE (f)-[:ABOUT]->(r) "
        "WITH f UNWIND $names_list AS name MATCH (s:Service {name: name}) MERGE (f)-[:NAMES]->(s)",
        {"id": e["id"], "names": ", ".join(e["value"]["names"]), "names_list": e["value"]["names"], "quote": ev["quote"],
         "evidence": f"{ev['repo']} {ev['file']}:{ev['line']}", "by": e["by"], "on": e["on"], "repo": ev["repo"],
         "setting": e["value"].get("setting")})


def record_says(conn, seed: Seed, evidence: dict, setting: str | None = None, by: str = "agent",
                today: str | None = None, journal: Path = JOURNAL, repos: Path = REPOS) -> dict:
    """Record what the project's own prose says about a dependency, checked against the file. Answers no question."""
    value = check_says(conn, seed, evidence, setting, repos)
    entries = read_journal(journal)
    if any(x["op"] == "says" and all(x["evidence"].get(k) == evidence[k] for k in ("repo", "file", "line")) for x in entries):
        raise Refused(f"{evidence['repo']} {evidence['file']}:{evidence['line']} is already recorded")
    entry = {"op": "says", "id": _next_id(entries, "says", "d"), "value": value, "evidence": {"kind": "repo", **evidence},
             "checked": True, "by": by, "on": today or date.today().isoformat()}
    append(entry, journal)
    apply_says(conn, entry)
    return entry


def apply_look(conn, e: dict) -> None:
    conn.execute(
        "MATCH (q:Question {id: $question}) MERGE (l:Look {id: $id}) "
        "SET l.places = $where, l.note = $note, l.by = $by, l.on = $on MERGE (l)-[:FOR]->(q) "
        "WITH q SET q.looks = COUNT { (:Look)-[:FOR]->(q) }", {"note": None, **e})


# ---- what the agent calls

def question(conn, qid: str) -> dict:
    row = next(iter(conn.execute(
        "MATCH (q:Question {id: $id}) RETURN q.id AS id, q.key AS key, q.kind AS kind, q.repo AS repo, "
        "q.subject AS subject, q.status AS status, q.text AS text", {"id": qid})), None)
    if row is None:
        raise Refused(f"no question {qid}; list them with: uv run python -m memory questions")
    return dict(row)


def record_fact(conn, seed: Seed, qid: str, value: dict, evidence: dict, by: str = "agent",
                today: str | None = None, journal: Path = JOURNAL, repos: Path = REPOS) -> dict:
    q = question(conn, qid)
    clean, checked = check(conn, seed, q, value, evidence, repos)
    entry = {"op": "fact", "id": _next_id(read_journal(journal), "fact", "f"), "question": qid, "value": clean,
             "evidence": evidence, "checked": checked, "by": by, "on": today or date.today().isoformat()}
    append(entry, journal)
    apply_fact(conn, entry)
    return entry


def record_look(conn, qid: str, where: list[str], note: str | None = None, by: str = "agent",
                today: str | None = None, journal: Path = JOURNAL) -> dict:
    question(conn, qid)
    entry = {"op": "look", "id": _next_id(read_journal(journal), "look", "l"), "question": qid, "where": where,
             "note": note, "by": by, "on": today or date.today().isoformat()}
    append(entry, journal)
    apply_look(conn, entry)
    return entry


def ask(conn, label: str, about: str, text: str, by: str = "agent", today: str | None = None,
        journal: Path = JOURNAL) -> dict:
    """The agent opens a question of its own, about a service, an organisation or a repository."""
    if label not in ("Service", "Org", "Repo"):
        raise Refused("a question is about a Service, an Org or a Repo")
    if not next(iter(conn.execute(f"MATCH (t:{label} {{name: $about}}) RETURN count(t) AS n", {"about": about})))["n"]:
        raise Refused(f"no {label} named {about!r} in the graph")
    entries = read_journal(journal)
    key = "open:" + _slug(text)
    if any(e["op"] == "open" and e["key"] == key for e in entries):
        raise Refused("that question is already open")
    entry = {"op": "open", "id": _next_id(entries, "open", "q"), "key": key, "kind": "open", "label": label,
             "about": about, "repo": about if label == "Repo" else None, "subject": about, "text": text, "by": by,
             "on": today or date.today().isoformat()}
    append(entry, journal)
    write_question(conn, entry)
    return entry


def journal_for(conn) -> Path:
    """The journal a store's memory is written to. A store grown from a lead (python -m lead) names its own, on its first move."""
    try:
        row = next(iter(conn.execute("MATCH (m:Move {id: 'm0'}) RETURN m.journal AS journal")), None)
    except Exception:  # a store with no Move label at all
        row = None
    return (ROOT / row["journal"]) if row and row["journal"] else JOURNAL
