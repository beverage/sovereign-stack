"""Read a provider account and fold what it shows into the store.

    uv run python -m account fly levelang-staging levelang-app
    uv run python -m account cloudflare levelang.app afterflow.stream

Read-only, and only what is named: for Fly.io it lists apps, machines, volumes, releases, certificates
and the names of settings in the named organisations; for Cloudflare, the DNS records of the named
zones and the Pages projects behind them (the token is read from CLOUDFLARE_API_TOKEN). It never keeps
a setting's value or an address, and never changes anything.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import relate

from scan.seed import DEFAULT_SEED, Seed

from . import SNAPSHOTS, sync
from . import cloudflare, fly

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    ap = argparse.ArgumentParser(prog="account", description=__doc__.splitlines()[0])
    ap.add_argument("provider", choices=("fly", "cloudflare"))
    ap.add_argument("orgs", nargs="*", help="what to read: organisation slugs (Fly.io) or zone names (Cloudflare)")
    ap.add_argument("--store", action="append", type=Path,
                    help="store to update (repeatable; default: stack.rl, and stack.live if it exists)")
    args = ap.parse_args()
    SNAPSHOTS.mkdir(exist_ok=True)
    if args.provider == "fly" and not args.orgs:
        ap.error("name at least one Fly.io organisation")
    if args.provider == "cloudflare" and not args.orgs:
        ap.error("name at least one Cloudflare zone")
    for org in args.orgs if args.provider == "fly" else []:
        snap = fly.collect(org)
        path = SNAPSHOTS / f"fly-{org}.json"
        path.write_text(json.dumps(snap, indent=1) + "\n")
        apps = snap["apps"]
        print(f"{org}: {len(apps)} apps, {sum(len(a['machines']) for a in apps)} machines "
              f"({sum(m['state'] == 'started' for a in apps for m in a['machines'])} started), "
              f"{sum(len(a['volumes']) for a in apps)} volumes, {sum(len(a['secret_names']) for a in apps)} secret names "
              f"-> {path.relative_to(ROOT)}")
    for snap in cloudflare.collect(args.orgs) if args.provider == "cloudflare" else []:
        path = SNAPSHOTS / f"cloudflare-{snap['org']}.json"
        path.write_text(json.dumps(snap, indent=1) + "\n")
        records = [r for z in snap["zones"] for r in z["records"]]
        print(f"account {snap['org']}: {len(snap['zones'])} zones, {len(records)} records ({sum(r['proxied'] for r in records)} proxied), "
              f"{len(snap['pages'])} Pages projects -> {path.relative_to(ROOT)}")
    stores = args.store or [p for p in (ROOT / "stack.rl", ROOT / "stack.live") if p.exists()]
    for store in stores:
        conn = relate.connect(str(store))
        done = sync(conn, Seed.load(DEFAULT_SEED))
        conn.close()
        print(f"{store.name}: {done['accounts']} accounts, {done['apps']} apps ({done['matched']} declared by a scanned repository), {done['hosts']} hostnames")


if __name__ == "__main__":
    main()
