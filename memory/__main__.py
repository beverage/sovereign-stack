"""The agent's side of the memory: list what is unknown, record a checked fact, record a fruitless search.

    uv run python -m memory questions [--repo R] [--kind K] [--all]
    uv run python -m memory show q12
    uv run python -m memory fact q12 --value cloud=aws --value code=eu-west-3 \\
        --repo move-together --file .env.example --line 18 --quote "AWS_REGION=eu-west-3"
    uv run python -m memory fact q40 --value country=US --url https://example.com/terms --quote "… a Delaware corporation …"
    uv run python -m memory looked q12 --where README.md --where infra/ --note "no region anywhere in the deploy files"
    uv run python -m memory fact q39 --value place=Paris \\
        --repo move-together --file scripts/bootstrap.mjs --line 82 --quote "Supabase in Paris"
    uv run python -m memory says --repo move-together --file db/client.ts --line 1 \\
        --quote "runs against Supabase, a Postgres on AWS, or a local one" --setting DATABASE_URL
    uv run python -m memory said [--repo R]
    uv run python -m memory ask --service "Qovery AI gateway" --text "Which model versions does the gateway pin?"

A fact is refused unless code can check it. Reads go to the store read-only; writes take the writer
briefly, which works beside `relate serve --read-only=live` on a directory store.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import relate

from scan.seed import DEFAULT_SEED, Seed

from . import JOURNAL, ROOT, Refused, ask, journal_for, question, record_fact, record_look, record_says


def default_store() -> str:
    live = ROOT / "stack.live"
    return str(live if live.is_dir() else ROOT / "stack.rl")


def cmd_questions(conn, args) -> None:
    rows = list(conn.execute(
        "MATCH (q:Question) WHERE ($all OR q.status = 'open') AND ($repo IS NULL OR q.repo = $repo) "
        "AND ($kind IS NULL OR q.kind = $kind) "
        "RETURN q.id AS id, q.kind AS kind, q.status AS status, q.text AS text, q.looks AS looks, q.opened AS opened "
        "ORDER BY q.kind, toInteger(substring(q.id, 1))", {"all": args.all, "repo": args.repo, "kind": args.kind}))
    for r in rows:
        looked = f"  [searched {r['looks']} time{'s' if r['looks'] != 1 else ''} already]" if r["looks"] else ""
        status = "" if r["status"] == "open" else f"  ({r['status']})"
        print(f"{r['id']:>4}  {r['kind']:<13} {r['text']}{status}{looked}")
    print(f"\n{len(rows)} question{'s' if len(rows) != 1 else ''}" + ("" if args.all else " open"))


def cmd_show(conn, args) -> None:
    q = question(conn, args.id)
    print(f"{q['id']} [{q['kind']}, {q['status']}] {q['text']}")
    for r in conn.execute("MATCH (f:Fact)-[:ANSWERS]->(:Question {id: $id}) RETURN f.id AS id, f.value AS value, "
                          "f.evidence AS evidence, f.quote AS quote, f.checked AS checked, f.as_of AS on, f.by AS by "
                          "ORDER BY f.as_of", {"id": args.id}):
        how = "checked against the file" if r["checked"] else "quoted from a page, not re-checked"
        print(f"  fact {r['id']}: {r['value']}  ({how}; {r['by']}, {r['on']})\n      {r['evidence']}: \"{r['quote']}\"")
    for r in conn.execute("MATCH (l:Look)-[:FOR]->(:Question {id: $id}) RETURN l.places AS places, l.note AS note, "
                          "l.on AS on ORDER BY l.on", {"id": args.id}):
        print(f"  searched {r['on']}, no checked fact came of it: {', '.join(r['places'])}" + (f"\n      note: {r['note']}" if r["note"] else ""))


def cmd_said(conn, args) -> None:
    rows = list(conn.execute(
        "MATCH (f:Fact {kind: 'document'})-[:ABOUT]->(r:Repo) WHERE $repo IS NULL OR r.name = $repo "
        "RETURN f.id AS id, f.evidence AS evidence, f.quote AS quote, f.value AS names, f.setting AS setting, f.as_of AS on "
        "ORDER BY toInteger(substring(f.id, 1))", {"repo": args.repo}))
    for r in rows:
        on = f"; setting {r['setting']}" if r["setting"] else ""
        print(f"{r['id']:>4}  {r['evidence']}: \"{r['quote']}\"\n      names {r['names']}{on} ({r['on']})")
    print(f"\n{len(rows)} line{'s' if len(rows) != 1 else ''} from the projects' own documents")


def main() -> None:
    ap = argparse.ArgumentParser(prog="memory", description=__doc__.splitlines()[0])
    ap.add_argument("--store", default=None, help="Relate store (default: stack.live if it exists, else stack.rl)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("questions", help="list open questions")
    p.add_argument("--repo"), p.add_argument("--kind"), p.add_argument("--all", action="store_true")
    p = sub.add_parser("show", help="one question with its facts and past searches")
    p.add_argument("id")
    p = sub.add_parser("fact", help="record a fact that answers a question; refused unless the evidence checks out")
    p.add_argument("id")
    p.add_argument("--value", action="append", required=True, metavar="KEY=VALUE")
    p.add_argument("--repo"), p.add_argument("--file"), p.add_argument("--line", type=int)
    p.add_argument("--url"), p.add_argument("--quote", required=True)
    p = sub.add_parser("says", help="record a line of the project's own prose that names a dependency; answers no question")
    p.add_argument("--repo", required=True), p.add_argument("--file", required=True), p.add_argument("--line", type=int, required=True)
    p.add_argument("--quote", required=True), p.add_argument("--setting")
    p = sub.add_parser("said", help="list the lines from the projects' own documents recorded so far")
    p.add_argument("--repo")
    p = sub.add_parser("looked", help="record where you searched and found nothing")
    p.add_argument("id"), p.add_argument("--where", action="append", required=True), p.add_argument("--note")
    p = sub.add_parser("ask", help="open a question of your own")
    p.add_argument("--service"), p.add_argument("--org"), p.add_argument("--about-repo"), p.add_argument("--text", required=True)
    args = ap.parse_args()
    store = args.store or default_store()
    if not Path(store).exists():
        sys.exit(f"no store at {store}; build one with: uv run python -m scan demo-repos/* --store stack.live")
    read_only = args.cmd in ("questions", "show", "said")
    conn = relate.connect(store, read_only=read_only)
    journal = journal_for(conn)  # a store grown from a lead keeps its own journal; memory/journal.jsonl is for the scanned store
    if journal != JOURNAL and not read_only and not journal.is_file():
        conn.close()
        sys.exit(f"refused: {store} was grown from a lead and its journal {journal} is missing; nothing is written without it")
    try:
        if args.cmd == "questions":
            cmd_questions(conn, args)
        elif args.cmd == "show":
            cmd_show(conn, args)
        elif args.cmd == "fact":
            value = dict(v.split("=", 1) for v in args.value)
            if args.url:
                evidence = {"kind": "web", "url": args.url, "quote": args.quote}
            elif args.repo and args.file and args.line:
                evidence = {"kind": "repo", "repo": args.repo, "file": args.file, "line": args.line, "quote": args.quote}
            else:
                raise Refused("evidence is either --repo --file --line --quote, or --url --quote")
            e = record_fact(conn, Seed.load(DEFAULT_SEED), args.id, value, evidence, journal=journal)
            how = "checked against the file; the graph is updated" if e["checked"] else \
                "kept as quoted from the page, not re-checked; the graph's own facts are unchanged"
            print(f"recorded {e['id']} for {args.id}: {e['value']} ({how})")
        elif args.cmd == "said":
            cmd_said(conn, args)
        elif args.cmd == "says":
            evidence = {"repo": args.repo, "file": args.file, "line": args.line, "quote": args.quote}
            e = record_says(conn, Seed.load(DEFAULT_SEED), evidence, args.setting, journal=journal)
            print(f"recorded {e['id']}: {args.repo} {args.file}:{args.line} names {', '.join(e['value']['names'])}"
                  + (f" for {args.setting}" if args.setting else "") + " (checked against the file; what the code shows is unchanged)")
        elif args.cmd == "looked":
            e = record_look(conn, args.id, args.where, args.note, journal=journal)
            print(f"recorded {e['id']} for {args.id}: searched {', '.join(args.where)}; no checked fact came of it")
        elif args.cmd == "ask":
            label, about = next(((lab, v) for lab, v in (("Service", args.service), ("Org", args.org),
                                                         ("Repo", args.about_repo)) if v), (None, None))
            if not label:
                raise Refused("say what the question is about: --service, --org or --about-repo")
            e = ask(conn, label, about, args.text, journal=journal)
            print(f"opened {e['id']}: {e['text']}")
    except Refused as why:
        conn.close()
        sys.exit(f"refused: {why}")
    conn.close()


if __name__ == "__main__":
    main()
