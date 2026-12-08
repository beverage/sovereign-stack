"""Read a provider account and fold what it shows into the store.

    uv run python -m account fly levelang-staging levelang-app
    uv run python -m account cloudflare levelang.app afterflow.stream
    uv run python -m account vercel --domain afterflow.stream --project edth-hackathon

Read-only, and only what is named: for Fly.io it lists apps, machines, volumes, releases, certificates
and the names of settings in the named organisations; for Cloudflare, the DNS records of the named
zones and the Pages projects behind them (the token is read from CLOUDFLARE_API_TOKEN); for Vercel, the
projects a named domain, project name or GitHub repository leads to, through the login the `vercel`
command already holds. It never keeps a setting's value or an address, and never changes anything.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import relate

from scan.seed import DEFAULT_SEED, Seed

from . import SNAPSHOTS, STATED, sync
from . import cloudflare, fly, vercel

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    ap = argparse.ArgumentParser(prog="account", description=__doc__.splitlines()[0])
    ap.add_argument("provider", choices=("fly", "cloudflare", "vercel"))
    ap.add_argument("orgs", nargs="*", help="what to read: organisation slugs (Fly.io) or zone names (Cloudflare)")
    ap.add_argument("--store", action="append", type=Path,
                    help="store to update (repeatable; default: stack.rl, and stack.live if it exists)")
    ap.add_argument("--domain", action="append", default=[], help="Vercel: read the projects that hold this domain (repeatable)")
    ap.add_argument("--project", action="append", default=[], help="Vercel: read the project of this name (repeatable)")
    ap.add_argument("--repo", action="append", default=[], metavar="OWNER/NAME",
                    help="Vercel: read the projects linked to this GitHub repository (repeatable)")
    ap.add_argument("--snapshots", type=Path, default=SNAPSHOTS, metavar="FOLDER",
                    help="folder the read is saved in and replayed from (default: account/snapshots)")
    ap.add_argument("--stated", type=Path, default=STATED, metavar="FILE", help="the owner's statements to replay (default: account/stated.json)")
    ap.add_argument("--no-sync", action="store_true", help="save the read and leave every store as it is")
    args = ap.parse_args()
    folder = args.snapshots.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    shown = lambda path: path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
    if args.provider == "fly" and not args.orgs:
        ap.error("name at least one Fly.io organisation")
    if args.provider == "cloudflare" and not args.orgs:
        ap.error("name at least one Cloudflare zone")
    if args.provider == "vercel" and (args.orgs or not (args.domain or args.project or args.repo)):
        ap.error("name what to read on Vercel with --domain, --project or --repo")
    for org in args.orgs if args.provider == "fly" else []:
        snap = fly.collect(org)
        path = folder / f"fly-{org}.json"
        path.write_text(json.dumps(snap, indent=1) + "\n")
        apps = snap["apps"]
        print(f"{org}: {len(apps)} apps, {sum(len(a['machines']) for a in apps)} machines "
              f"({sum(m['state'] == 'started' for a in apps for m in a['machines'])} started), "
              f"{sum(len(a['volumes']) for a in apps)} volumes, {sum(len(a['secret_names']) for a in apps)} secret names "
              f"-> {shown(path)}")
    for snap in cloudflare.collect(args.orgs) if args.provider == "cloudflare" else []:
        path = folder / f"cloudflare-{snap['org']}.json"
        path.write_text(json.dumps(snap, indent=1) + "\n")
        records = [r for z in snap["zones"] for r in z["records"]]
        print(f"account {snap['org']}: {len(snap['zones'])} zones, {len(records)} records ({sum(r['proxied'] for r in records)} proxied), "
              f"{len(snap['pages'])} Pages projects -> {shown(path)}")
    read = vercel.collect(args.domain, args.project, args.repo) if args.provider == "vercel" else []
    for snap in read:
        path = folder / f"vercel-{snap['org']}.json"
        path.write_text(json.dumps(snap, indent=1) + "\n")
        projects = snap["projects"]
        print(f"team {snap['org']}: {len(projects)} projects ({sum(bool(p['built_from']) for p in projects)} naming a repository), "
              f"{sum(len(p['domains']) for p in projects)} domains, {sum(len(p['env_names']) for p in projects)} setting names -> {shown(path)}")
    if args.provider == "vercel":
        nothing = sorted({f"{kind[:-1]} {name}" for snap in read for kind, names in snap["found_nothing_for"].items() for name in names})
        if not read:
            print("nothing named was found in the team the `vercel` command is set to; no snapshot written")
        elif nothing:
            print(f"found nothing for: {', '.join(nothing)}")
    stores = [] if args.no_sync else args.store or [p for p in (ROOT / "stack.rl", ROOT / "stack.live") if p.exists()]
    for store in stores:
        conn = relate.connect(str(store))
        done = sync(conn, Seed.load(DEFAULT_SEED), folder, args.stated)
        conn.close()
        print(f"{store.name}: {done['accounts']} accounts, {done['apps']} apps ({done['matched']} declared by a scanned repository), {done['hosts']} hostnames")


if __name__ == "__main__":
    main()
