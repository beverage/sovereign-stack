"""Write the page once, with its data baked in: index.html, What breaks and Where it runs as two views.

    uv run python pages.py                     # from stack.rl
    uv run python pages.py --store <store> --as-of 2025-12-31

Reads the store read-only. The data for each view is what serve.py hands a live page, computed by the
same functions (blast.build for What breaks, map.collect for Where it runs), so a baked page and a served
one show the same thing. The file needs no server: open it from disk, or serve the folder as it is.
blast.html and map.html beside it are the old addresses, kept as redirects to the view each one was.
"""
from __future__ import annotations

import argparse
import datetime
import json
from pathlib import Path

import relate

import blast
import map as map_page  # the data of Where it runs, not the built-in

HERE = Path(__file__).resolve().parent


def bake(template: str, marker: str, data: dict) -> str:
    assert template.count(marker) == 1, f"index.template.html should hold {marker} once"
    # "</" is escaped so that no text from a scanned repository can close the script element.
    return template.replace(marker, json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--store", type=Path, default=HERE / "stack.rl")
    ap.add_argument("--as-of", default=datetime.date.today().isoformat(), metavar="YYYY-MM-DD",
                    help="follow ownership as it stood on this date (default: today)")
    ap.add_argument("--outline", type=Path, default=HERE / "seed" / "world-110m.json")
    ap.add_argument("--out", type=Path, default=HERE / "index.html")
    args = ap.parse_args()

    breaks = blast.build(args.store, args.as_of)
    conn = relate.connect(str(args.store), read_only=True)
    try:
        where = map_page.collect(conn, args.outline)
    finally:
        conn.close()

    page = (HERE / "index.template.html").read_text(encoding="utf-8")
    page = bake(bake(page, "/*DATA:breaks*/null", breaks), "/*DATA:where*/null", where)
    args.out.write_text(page, encoding="utf-8")

    located = sum(1 for a in where["assets"] if a["code"])
    print(f"wrote {args.out.name} ({args.out.stat().st_size // 1024} KB)")
    print(f"  what breaks:   {len(breaks['answers'])} organisations, {sum(len(a['rows']) for a in breaks['answers'].values())} chain rows, "
          f"{sum(len(a['fronts']) for a in breaks['answers'].values())} hostnames in front, {len(breaks['questions'])} questions")
    print(f"  where it runs: {len(where['assets'])} assets, {located} with a region written down, {len(where['orgs'])} organisations")
    print(f"  {len(breaks['repos'])} repositories, {len(breaks['workspaces']['workspaces'])} workspaces")
    if where["world"].get("missing"):
        print(f"  no country outlines: seed/{where['world']['missing']} is not there, so the map draws pins on a blank sea")


if __name__ == "__main__":
    main()
