"""Scan repositories into a Relate store.

    uv run python -m scan demo-repos/* --store stack.rl

Repositories are read as data only. Nothing in them is run or installed.
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

from .build import load_links, load_repos
from .load import load_seed, open_fresh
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
    scanned = load_repos(conn, seed, sorted(p for p in args.repos if p.is_dir()), verbose=args.verbose)
    load_links(conn, scanned)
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
