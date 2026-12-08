"""Scan repositories into a Relate store.

    uv run python -m scan demo-repos/* --store stack.rl

Repositories are read as data only. Nothing in them is run or installed.
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

from .attribute import UNKNOWN, attribute_env, uses_edges
from .cross import calls_edges
from .load import load_calls, load_repo, load_seed, open_fresh
from .repo import scan_repo
from .seed import DEFAULT_SEED, Seed


def main() -> None:
    ap = argparse.ArgumentParser(prog="scan", description=__doc__.splitlines()[0])
    ap.add_argument("repos", nargs="+", type=Path, help="repository directories to read")
    ap.add_argument("--store", type=Path, default=Path("stack.rl"), help="Relate store to (re)build (default: stack.rl)")
    ap.add_argument("--seed", type=Path, default=DEFAULT_SEED)
    ap.add_argument("-v", "--verbose", action="store_true", help="print every attribution and unrecognised hostname")
    args = ap.parse_args()

    started = time.time()
    seed = Seed.load(args.seed)
    conn = open_fresh(args.store)
    load_seed(conn, seed)
    scanned = []
    for root in sorted(p for p in args.repos if p.is_dir()):
        facts = scan_repo(root, seed)
        scanned.append(facts)
        attributions, notes = attribute_env(facts, seed)
        uses = uses_edges(facts, attributions, seed)
        load_repo(conn, facts, uses, seed)
        hosted = {u["service"] for u in uses if u["service"] != UNKNOWN and seed.services[u["service"]].kind == "hosted"}
        print(f"\n{facts.name} @ {facts.commit}")
        print(f"  packages {len(facts.packages.nodes)}, dependency edges {len(facts.packages.depends)}, "
              f"declared {len(facts.packages.declared)}, features {len(facts.features)}")
        print(f"  source files {len(facts.code)}; imports resolved to {len(facts.file_imports)} files and "
              f"{len(facts.package_imports)} packages, {facts.unresolved_imports} left out (built-ins, assets, unknown)")
        print(f"  uses {len(uses)} edges from {len({u['file'] for u in uses})} files; hosted services: {', '.join(sorted(hosted)) or 'none'}")
        if facts.deploys:
            print("  deploys to: " + "; ".join(f"{d['service']} ({d['evidence'].split(': ')[0]})" for d in facts.deploys))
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
    conn.close()
    print(f"\nwrote {args.store} ({args.store.stat().st_size // 1024} KB) in {time.time() - started:.1f}s")


if __name__ == "__main__":
    main()
