"""Investigations: one lead each, grown in a folder of its own, for `serve.py --data DIR`.

An investigation is a folder DIR/<id>/ that holds:

    meta.json          who started it, from which lead, and when
    journal.jsonl      its journal (lead/README.md): the source its store is rebuilt from
    <lead>.live/       its Relate store
    repos/             public GitHub repositories it downloaded
    reads/accounts/    account reads it made
    reads/dns/         public DNS reads it made, or was given

Its World (lead.run_world) is that folder and fixtures/, the constructed examples, and nothing else. It never
reaches account/snapshots/, which holds the owner's real account reads, or demo-repos/, which holds cloned
private repositories, so a graph grown here holds only what this investigation found.

An investigation starts from a demo (start_demo: saved reads only, as recorded) or from a lead (start_lead: a
public GitHub owner or repository, or a hostname). One started from a lead downloads a repository when an entry is
followed, and makes a public DNS read of a hostname when one is followed and none is held, saving each in its
folder. A GitHub token, when one is given, is used for those requests and never written anywhere.

Uses the standard library, lead and github only. Nothing a lead names is run.
"""
from __future__ import annotations

import datetime
import json
import re
import secrets
import shutil
from pathlib import Path

import github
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


# The leads an investigation can start from, besides a demo.
LEADS = {"github": "a public GitHub owner, owner/repo or github.com/owner/repo", "host": "a public hostname, such as example.org"}


class Refused(Exception):
    """A request the checks did not let through. The message says why."""


def world(folder: Path) -> lead.World:
    """Where an investigation may look: its own folder, and the constructed examples under fixtures/.

    One started from a lead also reads public DNS live (meta.json says "live"); a demo reads only what it was given.
    """
    return lead.run_world(folder, live=bool((_meta(Path(folder)) or {}).get("live")))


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


def start_lead(data: Path, owner: str, kind: str, value: str, token: str | None = None, limit: int | None = None) -> dict:
    """Start an investigation from a lead: a public GitHub owner or repository (kind "github"), or a hostname ("host").

    Returns its record. A GitHub lead asks GitHub now (an owner's repositories, or a repository's size); `token` is
    a GitHub token, the judge's own when hosted, sent with that request and never written anywhere. Without one
    the record carries a note: GitHub allows 60 API calls an hour. Takes a few seconds: the store is built.
    """
    if kind not in LEADS:
        raise Refused(f"a lead here is {' or '.join(f'{k} ({v})' for k, v in LEADS.items())}")
    value = (value or "").strip()
    if kind == "github":
        try:
            login, repo = github.parse(value)
        except github.Refused as why:
            raise Refused(str(why)) from None
        value = f"{login}/{repo}" if repo else login
    else:
        value = value.lower().rstrip(".")
        if not lead.public_name(value):
            raise Refused(f"{value!r} is not a public hostname")
    if limit is not None and len(listing(data, owner)) >= limit:
        raise Refused(f"you have {limit} investigations, the most one person may keep here; delete one to start another")
    iid = secrets.token_hex(6)
    folder = Path(data) / iid
    meta = {"id": iid, "owner": owner, "title": f"github.com/{value}" if kind == "github" else value, "kind": kind, "value": value,
            "live": True, "constructed": False, "started": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
    try:
        for sub in ("repos", "reads/accounts", "reads/dns"):
            (folder / sub).mkdir(parents=True)
        (folder / "meta.json").write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
        entry = lead.start(kind, value, store_of(folder, meta), folder / "journal.jsonl", world=world(folder), token=token)
        if kind == "github" and entry["value"] != value:  # GitHub's own spelling of the name; the store keeps its name
            meta["title"] = f"github.com/{entry['value']}"
            (folder / "meta.json").write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
    except lead.Refused as why:
        shutil.rmtree(folder, ignore_errors=True)
        raise Refused(str(why)) from None
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return {**meta, **({"note": github.NO_TOKEN} if kind == "github" and not token else {})}


def follow(data: Path, owner: str, iid: str, frontier_id: str, token: str | None = None) -> dict:
    """Make one move in an investigation (lead.follow, in its World). `token` is a GitHub token for a download, never written."""
    found = get(data, owner, iid)
    if found is None:
        raise Refused(f"no investigation {iid!r} of yours")
    folder, meta = found
    try:
        return lead.follow(frontier_id, store_of(folder, meta), world=world(folder), token=token)
    except lead.Refused as why:
        raise Refused(str(why)) from None


def remove(data: Path, owner: str, iid: str) -> bool:
    """Delete an investigation and everything in its folder. False if there is none of that id for `owner`."""
    found = get(data, owner, iid)
    if found is None:
        return False
    shutil.rmtree(found[0])
    return True
