"""Investigations: one lead each, grown in a folder of its own, for `serve.py --data DIR`.

An investigation is a folder DIR/<id>/ that holds:

    meta.json          who started it, from which lead, and when
    journal.jsonl      its journal (lead/README.md): the source its store is rebuilt from
    <lead>.live/       its Relate store
    repos/             repositories it downloaded (none yet: public GitHub repositories come next)
    reads/accounts/    account reads it made
    reads/dns/         public DNS reads it made, or was given

Its World (lead.World) is that folder and fixtures/, the constructed examples, and nothing else. It never
reaches account/snapshots/, which holds the owner's real account reads, or demo-repos/, which holds cloned
private repositories, so a graph grown here holds only what this investigation found.

Uses the standard library and lead only. Nothing a lead names is run.
"""
from __future__ import annotations

import datetime
import json
import re
import secrets
import shutil
from pathlib import Path

import lead
import resolve

ROOT = Path(__file__).resolve().parent
ID = re.compile(r"^[0-9a-f]{12}$")

# The demos a page offers in one click. Both are constructed examples (fixtures/): no such company exists.
# Praxanto starts from its domain, as the recorded run runs/praxanto-domain.md does: every kind of move, and
# its two public DNS reads are real ones, saved on 9 December 2026, given to the investigation as it starts.
DEMOS = {
    "praxanto": {
        "title": "Praxanto, from its domain",
        "kind": "host", "value": "praxanto.example",
        "dns": ["bedrock-runtime.eu-west-3.amazonaws.com.json", "cloud.langfuse.com.json"],
        "about": "A booking platform for clinics: six repositories, and constructed Cloudflare, Vercel and Fly.io "
                 "accounts. Start from its domain and follow where it leads.",
    },
    "flanova": {
        "title": "Flanova, from its web app",
        "kind": "repo", "value": "flanova-web",
        "dns": [],
        "about": "A smaller stack of three repositories, on Scaleway. One move scans its web app. The web app calls "
                 "its API at a Scaleway address, and no move follows those yet, so the other two stay out of reach.",
    },
}


class Refused(Exception):
    """A request the checks did not let through. The message says why."""


def world(folder: Path) -> lead.World:
    """Where an investigation may look: its own folder, and the constructed examples under fixtures/."""
    folder = Path(folder).resolve()
    return lead.World(repos=(str(lead.ROOT / "fixtures" / "*" / "*"), str(folder / "repos" / "*")),
                      accounts=(lead.CONSTRUCTED, folder / "reads" / "accounts"),
                      dns=folder / "reads" / "dns")


def store_of(folder: Path, meta: dict) -> Path:
    """The investigation's store, named after its lead, so the page says what it reads from."""
    return Path(folder) / (re.sub(r"[^a-z0-9.-]+", "-", meta["value"].lower()).strip("-") + ".live")


def _meta(folder: Path) -> dict | None:
    try:
        return json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def get(data: Path, owner: str, iid: str) -> tuple[Path, dict] | None:
    """The investigation's folder and record, if it exists and belongs to `owner`; otherwise None."""
    if not ID.match(iid or ""):
        return None
    folder = Path(data) / iid
    meta = _meta(folder)
    if meta is None or meta.get("owner") != owner:
        return None
    return folder, meta


def listing(data: Path, owner: str) -> list[dict]:
    """The owner's investigations, newest first, each with how many moves it has made."""
    out = []
    for folder in sorted(Path(data).glob("*/")) if Path(data).is_dir() else []:
        meta = _meta(folder)
        if meta is None or meta.get("owner") != owner or not ID.match(folder.name):
            continue
        try:
            moves = len(lead.moves_of(lead.read_journal(folder / "journal.jsonl"))) - 1
        except (OSError, ValueError):
            moves = 0
        out.append({**meta, "moves": max(moves, 0)})
    return sorted(out, key=lambda m: m["started"], reverse=True)


def start_demo(data: Path, owner: str, demo: str, limit: int | None = None) -> dict:
    """Start an investigation from one of the demos. Returns its record. Takes a few seconds: the store is built."""
    if demo not in DEMOS:
        raise Refused(f"no demo named {demo!r}")
    if limit is not None and len(listing(data, owner)) >= limit:
        raise Refused(f"you have {limit} investigations, the most one person may keep here; delete one to start another")
    d = DEMOS[demo]
    iid = secrets.token_hex(6)
    folder = Path(data) / iid
    meta = {"id": iid, "owner": owner, "title": d["title"], "demo": demo, "kind": d["kind"], "value": d["value"],
            "constructed": True, "started": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
    try:
        for sub in ("repos", "reads/accounts", "reads/dns"):
            (folder / sub).mkdir(parents=True)
        for name in d["dns"]:
            shutil.copyfile(resolve.READS / name, folder / "reads" / "dns" / name)
        (folder / "meta.json").write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
        lead.start(d["kind"], d["value"], store_of(folder, meta), folder / "journal.jsonl", world=world(folder))
    except lead.Refused as why:
        shutil.rmtree(folder, ignore_errors=True)
        raise Refused(str(why)) from None
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return meta


def remove(data: Path, owner: str, iid: str) -> bool:
    """Delete an investigation and everything in its folder. False if there is none of that id for `owner`."""
    found = get(data, owner, iid)
    if found is None:
        return False
    shutil.rmtree(found[0])
    return True
