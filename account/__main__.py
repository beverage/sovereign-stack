"""Read a provider account and fold what it shows into the store.

    uv run python -m account fly levelang-staging levelang-app

Read-only: it lists apps, machines, volumes, releases, certificates and the names of settings. It
never reads a setting's value and never changes anything in the account.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import relate

from . import SNAPSHOTS, sync
from .fly import collect

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    ap = argparse.ArgumentParser(prog="account", description=__doc__.splitlines()[0])
    ap.add_argument("provider", choices=("fly",))
    ap.add_argument("orgs", nargs="+", help="organisation slugs to read")
    ap.add_argument("--store", action="append", type=Path,
                    help="store to update (repeatable; default: stack.rl, and stack.live if it exists)")
    args = ap.parse_args()
    SNAPSHOTS.mkdir(exist_ok=True)
    for org in args.orgs:
        snap = collect(org)
        path = SNAPSHOTS / f"fly-{org}.json"
        path.write_text(json.dumps(snap, indent=1) + "\n")
        apps = snap["apps"]
        print(f"{org}: {len(apps)} apps, {sum(len(a['machines']) for a in apps)} machines "
              f"({sum(m['state'] == 'started' for a in apps for m in a['machines'])} started), "
              f"{sum(len(a['volumes']) for a in apps)} volumes, {sum(len(a['secret_names']) for a in apps)} secret names "
              f"-> {path.relative_to(ROOT)}")
    stores = args.store or [p for p in (ROOT / "stack.rl", ROOT / "stack.live") if p.exists()]
    for store in stores:
        conn = relate.connect(str(store))
        done = sync(conn)
        conn.close()
        print(f"{store.name}: {done['accounts']} accounts, {done['apps']} apps, {done['matched']} of them declared by a scanned repository")


if __name__ == "__main__":
    main()
