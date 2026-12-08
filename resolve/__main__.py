"""Read where hostnames answer, from public DNS and published address ranges, and fold the reads into the store.

    uv run python -m resolve --held                       # the hostnames the store holds, and which have a saved read (no network)
    uv run python -m resolve api.gradium.ai u.expo.dev    # read these names, save each read, fold every saved read into the stores
    uv run python -m resolve                              # fold the saved reads into the stores; reads nothing (no network)

A read asks public DNS over HTTPS and fetches the providers' published lists; it needs no key. Each read
is saved under resolve/reads/ with its date, and every scan replays the saved reads, so the store rebuilds
with no network. Only the names in the CNAME chain and the matched ranges are kept, never an address.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import relate

from scan.seed import DEFAULT_SEED, Seed

from . import READS, RESOLVERS, Ranges, held, read, save, saved, summary, sync

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    ap = argparse.ArgumentParser(prog="resolve", description=__doc__.splitlines()[0])
    ap.add_argument("hosts", nargs="*", help="hostnames to read")
    ap.add_argument("--held", action="store_true", help="list the hostnames the store holds and which have a saved read; reads nothing")
    ap.add_argument("--store", action="append", type=Path,
                    help="store to read hostnames from (with --held) or to update (repeatable; default: stack.rl, and stack.live if it exists)")
    ap.add_argument("--resolver", choices=sorted(RESOLVERS), default="google", help="the public DNS-over-HTTPS service to ask (default: google)")
    ap.add_argument("--reads", type=Path, default=READS, metavar="FOLDER", help="folder the reads are saved in and replayed from (default: resolve/reads)")
    ap.add_argument("--no-sync", action="store_true", help="save the reads and leave every store as it is")
    args = ap.parse_args()
    seed = Seed.load(DEFAULT_SEED)
    stores = args.store or [p for p in (ROOT / "stack.rl", ROOT / "stack.live") if p.exists()]
    shown = lambda path: path.relative_to(ROOT) if path.resolve().is_relative_to(ROOT) else path
    if args.held:
        have = {s["host"]: s for s in saved(args.reads)}
        conn = relate.connect(str(stores[0]), read_only=True)
        try:
            hosts = held(conn)
        finally:
            conn.close()
        for h in hosts:
            mark = f"read {have[h['host']]['read']}" if h["host"] in have else "no read saved"
            made = " [constructed example]" if h["constructed"] else ""
            print(f"{h['host']}  ({h['service'] or 'zone hostname'}; {mark}){made}")
            for line in h["evidence"][:3]:
                print(f"    {line}")
            if len(h["evidence"]) > 3:
                print(f"    and {len(h['evidence']) - 3} more")
        print(f"\n{len(hosts)} hostnames held by {shown(stores[0])}, {sum(h['host'] in have for h in hosts)} with a saved read")
        return
    ranges = Ranges().load() if args.hosts else None
    for key, mark in ranges.marks.items() if ranges else ():
        print(f"list {key}: {mark.get('error') or 'published ' + str(mark.get('published') or mark.get('etag') or 'with no date')}")
    for host in args.hosts:
        snap = read(host, ranges, args.resolver)
        path = save(snap, args.reads)
        print(f"{summary(snap, seed)} -> {shown(path)}")
    for store in [] if args.no_sync else stores:
        conn = relate.connect(str(store))
        try:
            done = sync(conn, seed, args.reads)
        finally:
            conn.close()
        print(f"{store.name}: {done['reads']} reads; {done['fronts']} fronts, {done['regions']} regions, {done['holders']} holders, "
              f"{done['aliases']} aliases; {done['assets']} assets whose repository writes the name")


if __name__ == "__main__":
    main()
