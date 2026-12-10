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

An investigation starts from a demo (start_demo: saved reads only, as recorded), from a lead (start_lead: a
public GitHub owner or repository, or a hostname), or as a simulated workspace (start_sim: a constructed scenario
whose GitHub and Cloudflare answer at the wire, sim/). A workspace grows from the connectors attached to it
(attach), recorded in its connectors.json. One started from a lead downloads a repository when an entry is
followed, and makes a public DNS read of a hostname when one is followed and none is held, saving each in its
folder. A GitHub token, when one is given, is used for those requests and never written anywhere.

Uses the standard library, lead, github, sim and the account readers only. Nothing a lead names is run.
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
import sim
from account import aws, cloudflare, provenance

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
    meta = _meta(Path(folder)) or {}
    return lead.run_world(folder, live=bool(meta.get("live")), sim_name=meta.get("sim"))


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


# ---- simulated workspaces and their connectors

def start_sim(data: Path, owner: str, name: str, limit: int | None = None) -> dict:
    """Start a simulated workspace (sim/): no connector attached yet, so nothing to follow until one is. Returns its record."""
    if name not in sim.names():
        raise Refused(f"no simulated scenario named {name!r}")
    if limit is not None and len(listing(data, owner)) >= limit:
        raise Refused(f"you have {limit} investigations, the most one person may keep here; delete one to start another")
    s = sim.scenario(name)
    iid = secrets.token_hex(6)
    folder = Path(data) / iid
    meta = {"id": iid, "owner": owner, "title": f"{s['title']}, simulated", "sim": name, "kind": "workspace", "value": name,
            "constructed": True, "started": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
    try:
        for sub in ("repos", "reads/accounts", "reads/dns"):
            (folder / sub).mkdir(parents=True)
        for dns in s.get("dns", []):
            shutil.copyfile(resolve.READS / dns, folder / "reads" / "dns" / dns)
        (folder / "meta.json").write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
        (folder / "connectors.json").write_text("[]\n", encoding="utf-8")
        lead.start("workspace", name, store_of(folder, meta), folder / "journal.jsonl", world=world(folder))
    except lead.Refused as why:
        shutil.rmtree(folder, ignore_errors=True)
        raise Refused(str(why)) from None
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return meta


def connectors(data: Path, owner: str, iid: str) -> list[dict]:
    """The connectors a simulated workspace offers, each with whether it is attached and, if so, what it said when it was."""
    folder, meta = _workspace(data, owner, iid)
    s = sim.scenario(meta["sim"])
    attached = {c["provider"]: c for c in lead.connectors_of(world(folder))}
    offered = [("github", "GitHub", "simulated"), ("cloudflare", "Cloudflare", "simulated")] + \
              ([("aws", "AWS", "simulated")] if "aws" in s else []) + \
              [(k, v["title"], "saved") for k, v in s.get("saved", {}).items()]
    return [{"provider": k, "title": title, "how": how, "label": s["label"], "attached": k in attached, **attached.get(k, {})}
            for k, title, how in offered]


def attach(data: Path, owner: str, iid: str, provider: str) -> dict:
    """Attach one connector to a simulated workspace: ask the provider who the token is, as a real connector would, and record it.

    A simulated connector makes that call at its fake, over HTTP. A saved one copies its constructed read into the
    workspace's reads/accounts/. Either way the frontier gains a starting point for it. Returns the connector's record.
    """
    folder, meta = _workspace(data, owner, iid)
    s, name = sim.scenario(meta["sim"]), meta["sim"]
    current = lead.connectors_of(world(folder))
    if any(c["provider"] == provider for c in current):
        raise Refused(f"the {provider} connector is attached already")
    now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    if provider == "github":
        api, token = sim.github(name)
        try:
            who = github.who(token, api)
        except github.Refused as why:
            raise Refused(f"the simulated GitHub did not answer: {why}") from None
        record = {"provider": "github", "title": "GitHub", "how": "simulated", "who": who["login"],
                  "said": f"connected as {who['login']}, read-only ({', '.join(who['scopes'])})",
                  "evidence": f"GET /user at the simulated GitHub: {who['login']} ({s['label']})"}
    elif provider == "cloudflare":
        api, token = sim.cloudflare(name)
        try:
            got = cloudflare.verify(token, api)
            orgs = sorted({(z.get("account") or {}).get("id", "")[:8] for z in cloudflare.get("/zones", token, api=api)} - {""})
        except SystemExit as why:
            raise Refused(f"the simulated Cloudflare did not answer: {why}") from None
        if len(orgs) != 1:
            raise Refused(f"the token sees {len(orgs)} Cloudflare accounts; a connector here reads one")
        record = {"provider": "cloudflare", "title": "Cloudflare", "how": "simulated", "org": orgs[0], "who": f"account {orgs[0]}",
                  "said": f"the token is {got['status']} and read-only, and sees {len(got['zones'])} zone{'s' if len(got['zones']) != 1 else ''} "
                          f"({', '.join(got['zones'])}) in the account {orgs[0]}",
                  "evidence": f"GET /user/tokens/verify and /zones at the simulated Cloudflare ({s['label']})"}
    elif provider == "aws" and "aws" in s:
        api, creds = sim.aws(name)
        try:
            me = aws.who(creds, api)
        except aws.Refused as why:
            raise Refused(f"the simulated AWS did not answer: {why}") from None
        record = {"provider": "aws", "title": "AWS", "how": "simulated", "org": me["account"], "who": f"account {me['account']}",
                  "said": f"signed in to the account {me['account']} as the {me['kind'].replace('-', ' ')} {me['name']}, read-only",
                  "evidence": f"STS GetCallerIdentity at the simulated AWS, signed with Signature Version 4 ({s['label']})"}
    elif provider in s.get("saved", {}):
        source = lead.ROOT / s["saved"][provider]["read"]
        read = json.loads(source.read_text(encoding="utf-8"))
        shutil.copyfile(source, folder / "reads" / "accounts" / source.name)
        record = {"provider": provider, "title": s["saved"][provider]["title"], "how": "saved", "cloud": read["cloud"], "org": read["org"],
                  "file": source.name, "who": f"{read['service']} {read['org']}",
                  "said": f"a saved read of the {lead.ACCOUNT_WORDS.get(read['cloud'], read['service'] + ' account')} {read['org']} "
                          f"({provenance(read)}); no provider is asked", "evidence": lead.shown(source)}
    else:
        raise Refused(f"no connector named {provider!r} here")
    record["attached"] = now
    (folder / "connectors.json").write_text(json.dumps(current + [record], indent=1) + "\n", encoding="utf-8")
    return record


def _workspace(data: Path, owner: str, iid: str) -> tuple[Path, dict]:
    found = get(data, owner, iid)
    if found is None:
        raise Refused(f"no investigation {iid!r} of yours")
    if not found[1].get("sim"):
        raise Refused("connectors are attached to a simulated workspace only")
    return found
