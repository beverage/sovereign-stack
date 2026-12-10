"""Grow a store from one lead: the agent chooses what to follow, code does every read and every check.

    uv run python -m lead start repo praxanto-web [--store grown.live] [--journal runs/praxanto-web.jsonl]
    uv run python -m lead start github beverage [--store grown.live] [--folder runs/beverage]
    uv run python -m lead frontier [--store grown.live] [--json] [--all]
    uv run python -m lead follow app:praxanto-gateway [--store grown.live]
    uv run python -m lead trail "Amazon Cognito" [--store grown.live]
    uv run python -m lead replay runs/praxanto-web.jsonl --store runs/praxanto-replay.live
    uv run python -m lead auto --store grown.live [--budget 12] [--model mistral-medium-latest]   (MISTRAL_API_KEY in the shell)

The interface, the journal and the provenance in the graph are described in lead/README.md.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path

import github

from . import (DEFAULT_STORE, DEFAULT_WORLD, KIND_WORDS, ROOT, RUNS, Refused, constructed, counts, follow, frontier, journal_of,
               labelled, moves_of, read_journal, replay, run_world, shown, start, trail, world_of)


def _n(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def _new(before: list[str], after: list[str]) -> list[str]:
    return [x for x in after if x not in set(before)]


def _token() -> str | None:
    """GITHUB_TOKEN from the shell, if it is set. It is passed to GitHub and never printed or written."""
    return os.environ.get("GITHUB_TOKEN") or None


def _lead_words(kind: str, value: str) -> str:
    if kind == "workspace":  # a workspace started from connectors (the simulated providers' among them): no single lead
        return f"the workspace {value}, from its connectors"
    if kind == "github":
        return f"the GitHub {'repository' if '/' in value else 'owner'} {value}"
    return f"the {'repository' if kind == 'repo' else 'hostname'} {value}"


def _run_folder(folder: Path, force: bool) -> Path:
    """A run's own folder, ready: refused if it already holds another run's downloads or reads, unless --force empties them."""
    folder = folder.resolve()
    if ROOT.is_relative_to(folder):
        raise Refused(f"{folder} holds this repository; a run's folder is a folder of its own (default: runs/<name>/)")
    held = [p for p in (folder / "repos", folder / "reads") if p.is_dir() and any(p.iterdir())]
    if held and not force:
        raise Refused(f"{shown(folder)} already holds a run's downloads or reads; choose another --folder, "
                      "or pass --force to start over (it empties the folder's repos/ and reads/)")
    for p in held:
        shutil.rmtree(p)
    return folder


def cmd_start(args) -> None:
    plain = args.value
    if args.kind == "github":
        try:
            owner, repo = github.parse(args.value)
        except github.Refused as why:
            raise Refused(str(why)) from None
        plain = f"{owner}-{repo}" if repo else owner
    journal = Path(args.journal) if args.journal else RUNS / (re.sub(r"[^a-z0-9.-]+", "-", plain.lower()) + ".jsonl")
    folder = Path(args.folder) if args.folder else journal.with_suffix("") if args.kind == "github" else None
    world = run_world(_run_folder(folder, args.force)) if folder is not None else DEFAULT_WORLD
    token = _token() if args.kind == "github" else None
    entry = start(args.kind, args.value, Path(args.store), journal, args.force, world=world, token=token)
    have = counts(Path(args.store))
    print(f"started {shown(journal)}: the lead is {_lead_words(entry['kind'], entry['value'])}")
    if entry.get("listed"):
        left = entry["listing"]
        print(f"GitHub lists {_n(left['seen'], 'public repository', 'public repositories')} of {entry['value']}; "
              f"{_n(len(entry['listed']), 'is', 'are')} on the frontier (left out: {_n(left['forks'], 'fork')}, {left['archived']} archived; "
              f"at most the {github.LISTED} most recently pushed are kept)")
    if entry.get("folder"):
        print(f"the run's folder is {entry['folder']}: repositories are downloaded into its repos/ when followed"
              + (", and new public DNS reads are saved into its reads/dns/" if entry.get("live") else ""))
    if args.kind == "github" and not token:
        print(f"note: {github.NO_TOKEN}")
    print(f"store {shown(args.store)}: provider knowledge only ({_n(have['labels'].get('Org', 0), 'organisation')}, "
          f"{_n(have['labels'].get('Service', 0), 'service')}), {_n(len(have['repos']), 'repository', 'repositories')}")
    n = len(frontier(Path(args.store)))
    print(f"the frontier has {_n(n, 'entry', 'entries')}: uv run python -m lead frontier --store {shown(args.store)}")


def cmd_frontier(args) -> None:
    entries = frontier(Path(args.store), args.all)
    if args.json:
        print(json.dumps(entries, indent=1, ensure_ascii=False))
        return
    for e in entries:
        kind = KIND_WORDS[e["kind"]] + (f", {e['question_kind']}" if e.get("question_kind") else "")
        mark = "  (already searched)" if e["searched"] and e["kind"] != "question" else ""
        print(f"{e['rank']:>3}  {e['id']}  [{kind}]{mark}")
        print(f"     {e['why']}")
        for line in e["evidence"][:3]:
            print(f"       evidence: {line}")
        if len(e["evidence"]) > 3:
            print(f"       evidence: and {len(e['evidence']) - 3} more (--json lists all)")
        print(f"     move: {e['move'] or 'none'}" + (f"   {e['command']}" if e["command"] else "   (not downloaded: the reason is above)" if e.get("github")
                                                      else "   (nothing to run: no read is held, and nothing is cloned)"))
    can = sum(1 for e in entries if e["follow"] and not e["searched"])
    print(f"\n{_n(len(entries), 'entry', 'entries')} on the frontier of {shown(args.store)}, {can} that lead can follow now")


def cmd_follow(args) -> None:
    done = follow(args.id, Path(args.store), token=_token())
    move, was, now = done["move"], done["before"], done["after"]
    print(f"{move['id']} {move['move']} {move['target']}")
    for line in done["said"]:
        print(f"  {line}")
    if move.get("path"):
        name = Path(move["path"]).name
        print(f"  scanned {labelled(name, move['path'])} at {move['path']} (read as data; nothing in it was run)")
    added = []
    for key, one, many in (("repos", "repository", "repositories"), ("accounts", "account", None), ("zones", "zone", None),
                           ("resolutions", "public DNS read", None),
                           ("deployments", "app or project in the account", "apps or projects in the account"),
                           ("services", "service now reached", "services now reached"),
                           ("organisations", "organisation now reached", "organisations now reached"),
                           ("calls", "call between repositories", "calls between repositories")):
        new = _new(was[key], now[key])
        if new:
            added.append(f"{_n(len(new), one, many)} ({', '.join(new)})")
    for label, one in (("File", "file"), ("Package", "package"), ("Host", "hostname")):
        more = now["labels"].get(label, 0) - was["labels"].get(label, 0)
        if more:
            added.append(_n(more, one))
    if now["questions"] != was["questions"]:
        added.append(f"open questions {was['questions']} -> {now['questions']}")
    print("  added: " + ("; ".join(added) if added else "nothing new in the graph beyond the record of the move"))
    print(f"  graph: {was['nodes']} -> {now['nodes']} nodes, {was['relationships']} -> {now['relationships']} relationships")
    new = done["new_frontier"]
    print(f"  frontier: {_n(len(new), 'new entry', 'new entries')}" + (f" ({', '.join(new[:8])}{', ...' if len(new) > 8 else ''})" if new else ""))


def cmd_trail(args) -> None:
    found = trail(args.name, Path(args.store))
    if found["reached"]:
        by_repo: dict[str, list[dict]] = {}
        for r in found["reached"]:
            by_repo.setdefault(r["repo"], []).append(r)
        print(f"{found['name']} is reached from {_n(len(by_repo), 'repository', 'repositories')}:")
        for repo, rows in by_repo.items():
            r = rows[0]
            through = "" if r["first"] == r["service"] else f" uses {r['first']}, which leads on to {r['service']}"
            where = f"{r['evidence']} ({r['via']})" if r["file"] else f"{r['via'].replace('_', ' ')}: {r['evidence']}"
            print(f"  {repo}: {where}{through}" + (f"  (and {len(rows) - 1} more)" if len(rows) > 1 else ""))
        print("found by these moves, from the first lead:")
    else:
        print(f"{found['name']}, from the first lead:")
    for m in found["moves"]:
        if m["kind"] == "lead":
            print(f"  {m['id']:<4}{'lead':<14}{_lead_words(m['lead_kind'], m['target'])}")
            continue
        target = labelled(m["target"], m["path"]) if m["path"] else m["target"]
        print(f"  {m['id']:<4}{m['kind']:<14}{target}" + (f"  <- {m['from']}" if m["from"] else ""))
        print(f"      {m['why']}")
        for line in m["evidence"] or []:
            print(f"      evidence: {line}")
        if m["nothing"]:
            print(f"      found nothing: {m['note']}")


def cmd_auto(args) -> None:
    """Let the agent choose up to --budget moves: Mistral with MISTRAL_API_KEY, or a stand-in that replays a recorded run."""
    from .agent import Mistral, Recorded, run
    store = Path(args.store)
    world = world_of(read_journal(journal_of(store))[0])
    model = Recorded(Path(args.stand_in)) if args.stand_in else Mistral(os.environ.get("MISTRAL_API_KEY") or "", model=args.model)
    print(f"the agent: {model.name}; up to {_n(args.budget, 'move')} in {shown(store)}. Code makes every move and its check.")

    def say(turn: dict) -> None:
        used = f"  ({turn['tokens']:,} tokens)" if turn.get("tokens") else ""
        if turn["tool"] == "follow":
            head = f"{turn['move']} {turn['entry']}" if turn.get("move") else f"refused {turn['entry']}"
            print(f"  {head}{used}\n      because: {turn.get('reason') or '(no reason given)'}")
            if turn.get("refused"):
                print(f"      {turn['refused']}")
            elif turn.get("nothing"):
                print("      found nothing")
            elif turn.get("found"):
                print(f"      found {', '.join(turn['found'])}")
        else:
            print(f"  {turn.get('said') or turn.get('refused') or turn['tool']}{used}")

    done = run(store, model, world, budget=args.budget, say=say,
               follow=lambda fid, chosen_by: follow(fid, store, world=world, token=_token(), chosen_by=chosen_by))
    print(f"stopped: {done['ended']}. {_n(done['moves'], 'move')}, {done['tokens']:,} tokens; "
          f"the graph went from {done['before']} to {done['after']} nodes.")


def cmd_replay(args) -> None:
    done = replay(Path(args.journal), Path(args.store))
    have = done["counts"]
    print(f"replayed {shown(args.journal)} into {shown(args.store)}: {_n(done['moves'], 'move')}, "
          f"{_n(len(have['repos']), 'repository', 'repositories')}")
    print(f"nodes {have['nodes']}, relationships {have['relationships']}")
    if done["questions_not_in_journal"]:
        print(f"note: the store raises {_n(done['questions_not_in_journal'], 'question')} the journal does not hold yet; the journal was not written")


def main() -> None:
    ap = argparse.ArgumentParser(prog="lead", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    store = lambda p, required=False: p.add_argument("--store", default=None if required else DEFAULT_STORE, required=required,
                                                    help=f"the grown store, a directory (default: {DEFAULT_STORE})")
    p = sub.add_parser("start", help="empty the store, load provider knowledge only, record the lead")
    p.add_argument("kind", choices=("repo", "host", "github")), p.add_argument("value", help="a directory name on disk (repo), "
                   "a domain (host), or a public GitHub owner, owner/repo or github.com/owner/repo (github)")
    p.add_argument("--journal", help="the run's journal (default: runs/<value>.jsonl)")
    p.add_argument("--folder", help="give the run a folder of its own: repositories downloaded from GitHub and new public DNS "
                   "reads go there, and the run looks only there and in fixtures/ (default for github: the journal's path "
                   "without .jsonl; without it, a repo or host run reads only saved files, as before)")
    p.add_argument("--force", action="store_true", help="start over a journal (and a folder) that already holds a run")
    store(p)
    p = sub.add_parser("frontier", help="what could be followed next, read from the graph, ranked")
    p.add_argument("--json", action="store_true"), p.add_argument("--all", action="store_true", help="also questions that are closed")
    store(p)
    p = sub.add_parser("follow", help="make one move, with its check")
    p.add_argument("id"), store(p)
    p = sub.add_parser("trail", help="the path from the first lead to a repository, service, organisation, zone or account")
    p.add_argument("name"), store(p)
    p = sub.add_parser("auto", help="let the agent choose the moves (Mistral; MISTRAL_API_KEY in the shell)")
    p.add_argument("--budget", type=int, default=12, help="the most moves it may make (default 12)")
    p.add_argument("--model", default="mistral-medium-latest", help="the Mistral model (default mistral-medium-latest)")
    p.add_argument("--stand-in", metavar="JOURNAL", help="no model: replay a recorded run's moves in order, to try the loop without a key")
    store(p)
    p = sub.add_parser("replay", help="rebuild a store from a run's journal")
    p.add_argument("journal"), store(p, required=True)
    args = ap.parse_args()
    try:
        {"start": cmd_start, "frontier": cmd_frontier, "follow": cmd_follow, "trail": cmd_trail, "replay": cmd_replay,
         "auto": cmd_auto}[args.cmd](args)
    except Refused as why:
        sys.exit(f"refused: {why}")


if __name__ == "__main__":
    main()
