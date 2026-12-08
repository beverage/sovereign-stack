"""Scan repositories into a Relate store.

    uv run python -m scan demo-repos/* --store stack.rl

Repositories are read as data only. Nothing in them is run or installed.
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

from .assets import assets as find_assets
from .attribute import UNKNOWN, attribute_env, uses_edges
from .cross import calls_edges
from .load import load_assets, load_calls, load_repo, load_seed, open_fresh
from .repo import scan_repo
from .seed import DEFAULT_SEED, Seed

import connectors
import workspaces
from account import sync as sync_account
from memory import sync as sync_memory


def main() -> None:
    ap = argparse.ArgumentParser(prog="scan", description=__doc__.splitlines()[0])
    ap.add_argument("repos", nargs="+", type=Path, help="repository directories to read")
    ap.add_argument("--store", type=Path, default=Path("stack.rl"),
                    help="Relate store to (re)build: a .rl file, or a directory that a live server can follow (default: stack.rl)")
    ap.add_argument("--seed", type=Path, default=DEFAULT_SEED)
    ap.add_argument("-v", "--verbose", action="store_true", help="print every attribution and unrecognised hostname")
    args = ap.parse_args()

    started = time.time()
    seed = Seed.load(args.seed)
    conn = open_fresh(args.store)
    load_seed(conn, seed)
    scanned = []
    known: dict[str, str] = {}  # provider -> the repository that first needed it
    for root in sorted(p for p in args.repos if p.is_dir()):
        facts = scan_repo(root, seed)
        scanned.append(facts)
        attributions, notes = attribute_env(facts, seed)
        uses = uses_edges(facts, attributions, seed)
        load_repo(conn, facts, uses, seed)
        found = find_assets(facts, uses, attributions, seed)
        load_assets(conn, found)
        hosted = {u["service"] for u in uses if u["service"] != UNKNOWN and seed.services[u["service"]].kind == "hosted"}
        print(f"\n{facts.name} @ {facts.commit}")
        print(f"  packages {len(facts.packages.nodes)}, dependency edges {len(facts.packages.depends)}, "
              f"declared {len(facts.packages.declared)}, features {len(facts.features)}")
        print(f"  source files {len(facts.code)}; imports resolved to {len(facts.file_imports)} files and "
              f"{len(facts.package_imports)} packages, {facts.unresolved_imports} left out (built-ins, assets, unknown)")
        print(f"  uses {len(uses)} edges from {len({u['file'] for u in uses})} files; hosted services: {', '.join(sorted(hosted)) or 'none'}")
        if facts.deploys:
            print("  deploys to: " + "; ".join(f"{d['service']} ({d['evidence'].split(': ')[0]})" for d in facts.deploys))
        # Provider facts are looked up once and kept: what this repository needs that an earlier one already brought in.
        counted = {u["service"] for u in uses if u["service"] in hosted
                   and not facts.files[u["file"]]["test"] and not facts.files[u["file"]]["probe"]}
        providers = sorted(counted | {d["service"] for d in facts.deploys})
        new = [s for s in providers if s not in known]
        known.update({s: facts.name for s in new})
        conn.execute("MATCH (r:Repo {name: $name}) SET r.scan_order = $order, r.providers = $providers, r.providers_new = $new",
                     {"name": facts.name, "order": len(scanned), "providers": providers, "new": new})
        conn.execute("UNWIND $new AS n MATCH (s:Service {name: n}) SET s.first_needed_by = $repo", {"new": new, "repo": facts.name})
        print(f"  memory: {len(providers)} providers, {len(providers) - len(new)} already known from earlier repositories, "
              f"{len(new)} new" + (": " + ", ".join(new) if new else ""))
        located = sorted({f"{a['service']} in {a['code']} ({a['evidence']})" for a in found if a["code"]})
        print(f"  assets {len(found)}, {len(located)} with a region written down" + (": " + "; ".join(located) if located else ""))
        unknown = sorted({a.var for a in attributions if a.service == UNKNOWN})
        if unknown:
            print(f"  unknown, nobody evidenced behind: {', '.join(unknown)}")
        for note in notes:
            print(f"  undecided: {note}")
        if args.verbose:
            for a in attributions:
                if a.service != UNKNOWN:
                    local = f"  [local alternative: {a.alt_local}]" if a.alt_local else ""
                    print(f"    {a.var} -> {a.service} ({a.confidence}): {a.basis}{local}")
            if facts.unrecognised_hosts:
                print("    hostnames in code not in the seed table: " + ", ".join(sorted(facts.unrecognised_hosts)))
    calls = calls_edges(scanned)
    load_calls(conn, calls)
    if calls:
        print("\ncalls between repositories (a file names the address of an app another repository deploys):")
        pairs: dict[tuple[str, str, str], set[str]] = {}
        for c in calls:
            pairs.setdefault((c["repo"], c["target"], c["app"]), set()).add(c["file"])
        from .repo import PROBE_PATH
        for (repo, target, app), files in sorted(pairs.items()):
            aside = sum(1 for f in files if PROBE_PATH.search(f))
            note = f", {aside} of them benchmark or spike scripts (set aside in the queries)" if aside else ""
            print(f"  {repo} -> {target} (app {app}): {len(files)} files{note}")
    seen = sync_account(conn, seed)
    if seen["accounts"]:
        print(f"\naccounts: {seen['accounts']} read earlier (account/snapshots/), {seen['apps']} apps, "
              f"{seen['matched']} of them declared by a scanned repository")
    print("\n" + workspaces.summary(workspaces.sync(conn)))  # after the accounts: a workspace holds accounts and zones too
    print(connectors.summary(connectors.sync(conn)))  # which providers a connector exists for; coverage itself is derived, not stored
    mem = sync_memory(conn, seed)
    print(f"\nmemory: {mem['questions']} questions on record, {mem['open']} open; replayed {mem['facts']} facts and "
          f"{mem['looks']} fruitless searches from memory/journal.jsonl")
    for line in mem["skipped"]:
        print(f"  not replayed, {line}")
    conn.close()
    size = sum(f.stat().st_size for f in args.store.rglob("*") if f.is_file()) if args.store.is_dir() else args.store.stat().st_size
    print(f"wrote {args.store} ({size // 1024} KB) in {time.time() - started:.1f}s")


if __name__ == "__main__":
    main()
