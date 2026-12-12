"""Serve the page from a store while it grows: What breaks and Where it runs, two views of one page.

    uv run python serve.py                     # grown.live if it is there, else stack.live, else stack.rl
    uv run python serve.py --store <store>

pages.py writes the page once, with its data baked in (index.html). This serves the same template with
no data in it: each view then asks for its data, and asks again every few seconds, so a store an agent
is growing is drawn as it grows. The data is what pages.py bakes in, computed by the same functions
(blast.build, map.collect); no query is repeated here. blast.html and map.html, the old addresses, are
served as they are: each sends its link on to the view it was.

It listens on 127.0.0.1 unless told otherwise, uses the standard library only, and opens the store
read-only, afresh for every read. A store is read again only when one of its files has changed, and a
page is told to redraw only when what was read differs from what it has. A store that is not there
yet, or cannot be read because it is being written, is not an error: the answer says so and carries
the last good read.

A grown store is rebuilt on every move (lead/README.md): emptied in place, then filled again. A read in
the middle of that would show a store that has lost what it held, so two rules keep the last good read
for a moment: a store written less than STILL seconds ago is not read yet, and a read that holds fewer
repositories than the last one is believed only once the store has been left alone for SETTLED seconds.

Beside the data, the answer lists the moves an agent has made in the store, read from the graph.

The hosted version (Dockerfile, hosted/start.sh) runs it with two more flags. `--host 0.0.0.0` listens
beyond this machine; the check that a request names 127.0.0.1 or localhost, which keeps a web page
from reaching a loopback server under another name, is then dropped, because a server meant to be
reached by any name has nothing behind it that such a page could reach. `--relate URL` forwards
Neo4j's Query API (everything under /db/, and the discovery document a client asks for at / with
`Accept: application/json`) to a `relate serve --http` on the same machine, so the pages and the
query API share one address and one port.

`--data DIR` turns on investigations (investigations.py): /me lists them and starts one from a lead, and
each is served at /i/<id>/ from a store of its own, with the same page. A form is accepted only from this
server's own pages, so another web page cannot start or delete an investigation here.

With GITHUB_CLIENT_ID, GITHUB_CLIENT_SECRET and SESSION_KEY set, each person signs in with GitHub
(users.py) and sees only the investigations they started; one who has not signed in can look at /me but
can start, follow or delete nothing. /privacy says what is kept, and deletes it. Without the three, on
127.0.0.1, there is one person and no sign-in, as before. A server that listens beyond loopback refuses
--data unless the three are set, with --url naming the address the OAuth App's callback is on.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import hmac
import html
import http.client
import ipaddress
import json
import os
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, parse_qsl, urlsplit

import relate

import ask as asking
import blast
import github
import export
import investigations
import lead
from lead import agent
from lead.agent import BUDGET
import map as map_page  # the data of Where it runs, not the built-in
import sim
import splash
import users

HERE = Path(__file__).resolve().parent
DEFAULTS = ("grown.live", "stack.live", "stack.rl")
OUTLINE = HERE / "seed" / "world-110m.json"
STILL, SETTLED = 1.0, 5.0  # seconds; see the note on rebuilds above

# Forwarding to Relate's HTTP Query API (--relate). A statement is a few lines of Cypher, so a body
# past BODY is refused here; Relate cancels a statement at its own timeout, and WAIT covers that.
BODY, WAIT = 64 * 1024, 30.0
ASKED = ("accept", "authorization", "content-type", "origin", "access-control-request-method",
         "access-control-request-headers", "host")  # request headers passed on; the rest stay here
ANSWERED = ("content-type", "vary", "access-control-allow-origin", "access-control-allow-methods",
            "access-control-allow-headers", "access-control-allow-credentials", "access-control-max-age",
            "access-control-expose-headers", "location")  # answer headers passed back

# The moves made so far in a grown store, in order, each with the move it followed and what it found
# (lead/README.md, "Provenance in the graph"). A store built by a plain scan holds none.
MOVES = """
MATCH (m:Move)
OPTIONAL MATCH (m)-[:FROM]->(b:Move)
OPTIONAL MATCH (m)-[:FOUND]->(x)
RETURN m.id AS id, m.kind AS kind, m.target AS target, m.lead_kind AS lead_kind, m.why AS why, m.evidence AS evidence,
       m.on AS on, m.nothing AS nothing, m.note AS note, m.path AS path, m.read AS read, b.id AS came_from, m.n AS n,
       m.chosen_by AS chosen_by, m.chosen_reason AS chosen_reason, m.chosen_tokens AS chosen_tokens,
       collect(labels(x)[0] + ' ' + coalesce(x.name, x.key)) AS found
ORDER BY n
"""


def read_blast(store: Path) -> dict:
    return blast.build(store, datetime.date.today().isoformat())


def read_map(store: Path) -> dict:
    conn = relate.connect(str(store), read_only=True)
    try:
        return map_page.collect(conn, OUTLINE)
    finally:
        conn.close()


def read_graph(store: Path) -> dict:
    return export.graph(store)


def read_moves(store: Path) -> list[dict]:
    conn = relate.connect(str(store), read_only=True)
    try:
        return [dict(r) for r in conn.execute(MOVES)]
    finally:
        conn.close()


def fingerprint(store: Path) -> tuple | None:
    """Every file of the store with its size and the time it was written: None when the store is not there."""
    if not store.exists():
        return None
    seen = []
    for f in [store] if store.is_file() else store.rglob("*"):
        try:
            if f.is_file():
                stat = f.stat()
                seen.append((str(f), stat.st_mtime_ns, stat.st_size))
        except OSError:  # a file removed between the listing and the look: the next look sees the store without it
            pass
    return tuple(sorted(seen))


class Feed:
    """One page's data: read from the store when the store has changed, and kept until the next good read."""

    def __init__(self, name: str, read) -> None:
        self.name, self.read = name, read
        self.lock = threading.Lock()
        self.seen: tuple | None = None   # the store's fingerprint at the last good read
        self.body: str | None = None     # the data of the last good read, as JSON
        self.moves = "[]"                # the moves of the last good read, as JSON
        self.repos = 0                   # how many repositories the last good read held
        self.version: str | None = None  # a hash of that data: a page redraws when this differs from what it has
        self.said: str | None = None     # the last trouble printed, so that a poll every few seconds prints it once
        self.settled: tuple | None = None  # a fingerprint known to be finished: a move made by this server wrote it
        self.parsed: tuple[str, dict] | None = None  # (version, data) of the last good read, for a question about it

    def data(self, store: Path) -> dict | None:
        """The last good read as data, read again first if the store has changed: what the view draws, for Ask."""
        self.answer(store, self.version)
        with self.lock:
            if self.body is None:
                return None
            if self.parsed is None or self.parsed[0] != self.version:
                self.parsed = (self.version, json.loads(self.body))
            return self.parsed[1]

    def answer(self, store: Path, have: str | None) -> str:
        with self.lock:
            now = fingerprint(store)
            changed = max((mtime for _, mtime, _ in now), default=None) if now else None
            still = time.time() - changed / 1e9 if changed else None  # how long the store has been left alone
            trouble = note = None
            if now is None:
                trouble, note = "missing", f"{store.name} is not there"
            elif now != self.seen and now != self.settled and self.body is not None and still is not None and still < STILL:
                trouble, note = "writing", f"{store.name} is being written"
            elif now != self.seen:
                try:
                    data, moves = self.read(store), read_moves(store)
                except Exception as error:  # being written, half written, or not a store: keep the last good read
                    locked = isinstance(error, relate.exceptions.OperationalError) and "lock" in str(error).lower()
                    trouble, note = "locked" if locked else "failed", f"{type(error).__name__}: {error}"
                else:
                    if len(data["repos"]) < self.repos and now != self.settled and still is not None and still < SETTLED:
                        trouble, note = "writing", f"{store.name} is being rebuilt"
                    else:
                        body = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
                        self.moves = json.dumps(moves, ensure_ascii=False, separators=(",", ":"))
                        version = hashlib.sha1((body + self.moves).encode("utf-8")).hexdigest()[:12]
                        if version != self.version:
                            print(f"{datetime.datetime.now():%H:%M:%S}  {self.name}: read {store.name} again, "
                                  f"{len(data['repos'])} repositories, {len(moves)} moves", flush=True)
                        self.seen, self.body, self.version, self.repos = now, body, version, len(data["repos"])
            if note != self.said:
                self.said = note
                if note:
                    print(f"{datetime.datetime.now():%H:%M:%S}  {self.name}: {note}" + ("; keeping the last good read" if self.body else ""),
                          file=sys.stderr, flush=True)
            head = {"store": store.name, "changed": changed / 1e9 if changed else None, "version": self.version,
                    "trouble": trouble, "note": note}
            fresh = self.body is not None and have != self.version
            return (json.dumps(head, ensure_ascii=False)[:-1] + ',"moves":' + (self.moves if fresh else "null") +
                    ',"data":' + (self.body if fresh else "null") + "}")


# ---- investigations (--data): the same page, at /i/<id>/, and the page that lists them, /me

LOCAL = "local"  # the one person an investigation belongs to on a server for this machine only
FORM = 4096      # a form here is a word or two; a body past this is refused

# Additions to the page's header when investigations are on: the brand leads home, and a crumb or a link on the right.
SHELL_STYLE = """<style>
  #top a.brand { flex: none; color: inherit; text-decoration: none; white-space: nowrap; }
  #top nav, #top nav a { flex: none; white-space: nowrap; }
  #top .crumb { align-self: center; flex: 0 1 auto; min-width: 0; max-width: 56ch; margin-left: -14px; color: var(--text-2); font-size: 12.5px;
                white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  #top .crumb b { color: var(--text); font-weight: 600; }
  /* a laptop's width: the name alone, closer together. The page's own words still say what is a constructed example. */
  @media (max-width: 1279px) { #top .crumb .aside { display: none; } }
  @media (min-width: 900px) and (max-width: 1279px) { #top { gap: 16px; } #top .crumb { margin-left: -8px; } }
  @media (max-width: 899px) { #top .crumb { margin-left: -6px; } }  /* the header's gap is 12px there: the dot stays clear of the brand */
  #top .build { align-self: center; flex: none; color: var(--text); font: inherit; font-size: 12.5px; text-decoration: none; background: transparent;
                 border: 1px solid var(--line); border-radius: 7px; padding: 4px 10px; cursor: pointer; }
  #top .build:hover, #top .build[aria-expanded="true"] { border-color: var(--text-2); }
  #top .build[hidden] { display: none; }
  #top .build .n { color: var(--text-2); font-variant-numeric: tabular-nums; margin-left: 4px; }
  #top .build:focus-visible { outline: 2px solid var(--eu); outline-offset: 2px; }
  @media (max-width: 599px) { #top .crumb { display: none; } }
</style>
</head>"""


# The main page's link to download its store: the store and graph.cypher, as Export gives a workspace.
EXPORT_LINK = ('<a class="build" href="/export" download title="Download this graph: the Relate store, and graph.cypher '
               'to load into Neo4j or Aura">Export</a>')


def shell(crumb: str = "", right: str = "", title: str | None = None, head: str = "") -> bytes:
    """The page's template with the header additions for investigations. Everything passed in is already escaped."""
    page = (HERE / "index.template.html").read_text(encoding="utf-8")
    for old, new in (("</head>", head + SHELL_STYLE),
                     ('<span class="brand">sovereign-stack</span>', '<a class="brand" href="/">sovereign-stack</a>' + crumb),
                     ('<span class="grow"></span>', '<span class="grow"></span>' + right),
                     ("<title>Where it runs, who you sign with, who controls it</title>", f"<title>{title} · sovereign-stack</title>" if title else None)):
        if new is not None:
            assert page.count(old) == 1, f"index.template.html no longer has exactly one {old!r}"
            page = page.replace(old, new, 1)
    return page.encode("utf-8")


# What the page is told of each entry on the frontier: no command lines, no paths on this machine but the evidence.
FRONTIER_FIELDS = ("id", "kind", "move", "follow", "why", "evidence", "searched", "rests", "from", "github")


def counted(c: dict) -> dict:
    return {"nodes": c["nodes"], "relationships": c["relationships"], "repos": len(c["repos"])}


class Busy(Exception):
    """A move or an agent run is already under way in this investigation."""


class Room:
    """What the server keeps for one investigation once its page has asked: its two feeds, its frontier, the lock that
    lets one move at a time be made in it, and the agent's run, if one was started. A move holds every read of the
    store while it rebuilds it."""

    def __init__(self, iid: str) -> None:
        self.feeds = {"/blast.json": Feed(f"{iid} what breaks", read_blast), "/map.json": Feed(f"{iid} the map", read_map),
                      "/graph.json": Feed(f"{iid} the graph", read_graph)}
        self.move = threading.Lock()  # held while a move is made
        self.read = threading.Lock()  # held while the frontier is read, and by a move
        self.frontier: tuple[str, str] | None = None  # (version, entries as JSON) of the last read
        self.agent: dict | None = None  # the agent's last run here: who, its turns, and why it ended
        self.stopping = False

    def agent_running(self) -> bool:
        return bool(self.agent and self.agent["running"])

    def frontier_answer(self, folder: Path, meta: dict, have: str | None, agent_off: str | None = None,
                        agent_name: str | None = None, bring_key: str | None = None, bring_keys: dict | None = None) -> str:
        """The frontier, read again only when the store has changed; while a move is being made, the list as it was.
        Always with the agent's run, and why the agent cannot be started here, if it cannot. `bring_key` names the
        model a visitor's own Mistral key would run, when this server takes one, and `bring_keys` the model for each
        kind of key it takes: {"mistral": name, "claude": name, "openai": name}."""
        busy = self.move.locked()
        if busy:
            version, body = self.frontier or (None, "null")
        else:
            with self.read:
                store = investigations.store_of(folder, meta)
                attached = (folder / "connectors.json").read_text(encoding="utf-8") if meta.get("sim") and (folder / "connectors.json").is_file() else ""
                version = hashlib.sha1((repr(fingerprint(store)) + attached).encode("utf-8")).hexdigest()[:12]
                if self.frontier is None or self.frontier[0] != version:
                    try:
                        entries = lead.frontier(store, world=investigations.world(folder))
                    except Exception as error:  # not there yet, or not readable: the page says so and asks again
                        return json.dumps({"version": None, "busy": False, "trouble": f"{type(error).__name__}: {error}", "entries": None})
                    self.frontier = (version, json.dumps([{k: e.get(k) for k in FRONTIER_FIELDS} for e in entries],
                                                         ensure_ascii=False, separators=(",", ":")))
                body = self.frontier[1]
        agent = dict(self.agent, turns=self.agent["turns"][-60:]) if self.agent else None
        shelf = investigations.connectors(folder.parent, meta["owner"], meta["id"]) if meta.get("sim") else None
        head = json.dumps({"version": version, "busy": busy or self.agent_running(), "trouble": None, "agent": agent,
                           "agent_off": agent_off, "agent_name": agent_name, "bring_key": bring_key, "bring_keys": bring_keys,
                           "budget": BUDGET,
                           "connectors": shelf}, ensure_ascii=False)[:-1]
        return head + ',"entries":' + (body if have != version else "null") + "}"

    def make_move(self, folder: Path, meta: dict, frontier_id: str, token: str | None, chosen_by: dict) -> dict:
        """Make one move, if it is on the frontier and no other move is being made: lead.follow's result. Raises Busy,
        or lead.Refused with words fit for the page. A GitHub repository is downloaded now (up to a minute) and a
        hostname read live (a few seconds), so the reads of the store wait that long. `token` is a GitHub token for
        the download: sent to GitHub, never written."""
        if not self.move.acquire(blocking=False):
            raise Busy("A move is already being made in this investigation. The list is read again when it is done.")
        try:
            with self.read, self.feeds["/blast.json"].lock, self.feeds["/map.json"].lock, self.feeds["/graph.json"].lock:
                store, world = investigations.store_of(folder, meta), investigations.world(folder)
                entry = next((e for e in lead.frontier(store, world=world) if e["id"] == frontier_id), None)
                if entry is None:
                    raise lead.Refused(f"{frontier_id[:200]} is not on this investigation's frontier now: it has been "
                                       "followed, or the page is behind. The list has been read again.")
                if entry["kind"] == "question":
                    raise lead.Refused(f"{frontier_id} is an open question, and no move answers it: {entry['why']}")
                if not entry["follow"] or entry["searched"]:
                    raise lead.Refused(f"{frontier_id} is not a move this page can make: {entry['why']}")
                done = lead.follow(frontier_id, store, world=world, token=token, chosen_by=chosen_by)
                now = fingerprint(store)
                for feed in self.feeds.values():
                    feed.settled = now
                self.frontier = None
        finally:
            self.move.release()
        move = done["move"]
        print(f"{datetime.datetime.now():%H:%M:%S}  {meta['id']} {move['id']} {move['move']} {move['target']}: "
              f"{done['before']['nodes']} -> {done['after']['nodes']} nodes" + (f" (chosen by {chosen_by.get('model')})" if chosen_by.get("model") else ""),
              flush=True)
        return done

    def follow(self, folder: Path, meta: dict, frontier_id: str, token: str | None = None) -> tuple[int, dict]:
        """Follow, clicked on the page: the move, or why not, for the page."""
        if self.agent_running():
            return 409, {"refused": "The agent is choosing the moves in this investigation. Stop it first, or wait for it to end."}
        try:
            done = self.make_move(folder, meta, frontier_id, token, {"by": "person", "how": "Follow on the page"})
        except (Busy, lead.Refused) as why:
            return 409, {"refused": str(why)}
        except Exception as error:  # GitHub or a DNS reader did not answer as it should: nothing was added
            print(f"{datetime.datetime.now():%H:%M:%S}  {meta['id']} {frontier_id}: {type(error).__name__}: {error}", file=sys.stderr, flush=True)
            return 502, {"refused": f"The move could not be made ({type(error).__name__}: {error}). Nothing was added to the graph."}
        move = done["move"]
        return 200, {"id": move["id"], "move": move["move"], "target": move["target"], "found": move.get("found", []),
                     "github": (move.get("github") or {}).get("repo"),
                     "nothing": bool(move.get("nothing")), "note": move.get("note"), "said": done["said"],
                     "before": counted(done["before"]), "after": counted(done["after"]), "new": done["new_frontier"]}

    def start_agent(self, folder: Path, meta: dict, model, token: str | None, budget: int = BUDGET, yours: bool = False) -> None:
        """Let the agent choose up to `budget` moves, in a thread of its own. Raises Busy if a run or a move is under way.
        `yours`: the model runs on the key the visitor sent. The key lives in `model`, which only this run's thread holds."""
        if self.agent_running() or self.move.locked():
            raise Busy("The agent is already choosing moves here, or a move is being made.")
        self.stopping = False
        self.agent = {"running": True, "model": model.name, "yours": yours, "budget": budget, "moves": 0, "tokens": 0, "turns": [], "ended": None,
                      "started": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
        store, world = investigations.store_of(folder, meta), investigations.world(folder)

        def said(turn: dict) -> None:
            self.agent["turns"].append(turn)
            self.agent["tokens"] += turn.get("tokens") or 0
            self.agent["moves"] += 1 if turn.get("move") else 0

        def move(fid: str, chosen_by: dict) -> dict:
            try:
                return self.make_move(folder, meta, fid, token, chosen_by)
            except Busy as why:
                raise lead.Refused(str(why)) from None

        def go() -> None:
            print(f"{datetime.datetime.now():%H:%M:%S}  {meta['id']} the agent starts: {model.name}, up to {budget} moves", flush=True)
            investigations.note(folder, "agent-start", model=model.name, budget=budget, yours=yours)
            try:
                done = agent.run(store, model, world, budget=budget, follow=move, say=said, stop=lambda: self.stopping)
                ended = done["ended"]
                if done.get("key_refused"):
                    self.agent["key_refused"] = True  # the page offers a field for another key
            except Exception as error:  # a fault in the loop: said on the page, and the investigation stays as it is
                ended = f"the agent stopped on an error ({type(error).__name__}: {error})"
            self.agent.update(running=False, ended=ended)
            investigations.note(folder, "agent-stop", model=model.name, ended=ended, moves=self.agent["moves"], tokens=self.agent["tokens"])
            print(f"{datetime.datetime.now():%H:%M:%S}  {meta['id']} the agent stopped: {ended}", flush=True)

        threading.Thread(target=go, daemon=True, name=f"agent {meta['id']}").start()


def lead_words(meta: dict) -> str:
    if meta["kind"] == "workspace":
        return "simulated connectors"
    if meta["kind"] == "github":
        return f"the GitHub {'repository' if '/' in meta['value'] else 'owner'} {meta['value']}"
    return f"{'the domain' if meta['kind'] == 'host' else 'the repository'} {meta['value']}"


ME_STYLE = """
  :root { color-scheme: dark; --surface: #191919; --line: #3a3a3a; --text: #efefef; --text-2: #9c9c9c; --eu: #338ced; --out: #e76624; }
  :root[data-theme="light"] { color-scheme: light; --surface: #ffffff; --line: #d9d9d9; --text: #191919; --text-2: #666666; --eu: #257de0; --out: #f47230; }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--surface); color: var(--text); font: 14px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }
  #top { height: 44px; display: flex; align-items: center; gap: 10px; padding: 0 20px; border-bottom: 1px solid var(--line); font-size: 13px; }
  #top a.brand { color: inherit; text-decoration: none; font-weight: 650; }
  #top .crumb { color: var(--text-2); }
  main { max-width: 760px; margin: 0 auto; padding: 32px 20px 64px; }
  h1 { font-size: 24px; margin: 0 0 6px; letter-spacing: -.01em; }
  h2 { font-size: 15px; margin: 36px 0 12px; }
  p { margin: 0 0 10px; }
  .lede { color: var(--text-2); max-width: 62ch; }
  .note { color: var(--text-2); font-size: 12.5px; }
  details.note summary { cursor: pointer; width: fit-content; }
  details.note p { max-width: 62ch; margin: 6px 0 0; }
  .tag { font-size: 11.5px; color: var(--text-2); border: 1px solid var(--line); border-radius: 999px; padding: 1px 8px; margin-left: 6px; white-space: nowrap; vertical-align: 1px; }
  .refused { border: 1px solid var(--out); border-radius: 8px; padding: 10px 12px; margin: 18px 0 0; }
  .demos { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 12px; }
  .demo { border: 1px solid var(--line); border-radius: 10px; padding: 14px 16px; display: flex; flex-direction: column; gap: 8px; }
  .demo h3 { font-size: 14px; margin: 0; }
  .demo p { color: var(--text-2); margin: 0; }
  .demo .tag { font-size: 12px; color: var(--text-2); }
  .demo form { margin-top: auto; }
  button { font: inherit; font-size: 13px; color: var(--text); background: transparent; border: 1px solid var(--line); border-radius: 7px; padding: 5px 12px; cursor: pointer; }
  button:hover { border-color: var(--text-2); }
  button.primary { border-color: var(--eu); }
  button.quiet { color: var(--text-2); font-size: 12.5px; padding: 3px 9px; }
  table { width: 100%; border-collapse: collapse; }
  th, td { text-align: left; padding: 8px 8px 8px 0; border-bottom: 1px solid var(--line); vertical-align: baseline; }
  th { font-size: 12px; font-weight: 600; color: var(--text-2); }
  td.n { font-variant-numeric: tabular-nums; }
  td a { color: var(--text); }
  td form { margin: 0; text-align: right; }
  form.lead { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin: 0 0 8px; }
  form.lead select, form.lead input { font: inherit; font-size: 13px; color: var(--text); background: transparent; border: 1px solid var(--line);
                                      border-radius: 7px; padding: 5px 8px; }
  form.lead input { flex: 1; min-width: 220px; }
  form.lead select:focus-visible, form.lead input:focus-visible, button:focus-visible { outline: 2px solid var(--eu); outline-offset: 1px; }
  #top .grow { flex: 1; }
  #top .who { color: var(--text-2); }
  #top .who b { color: var(--text); font-weight: 600; }
  #top a.link { color: var(--text-2); text-decoration: none; }
  #top a.link:hover, #top a.link:focus-visible { color: var(--text); }
  #top form { margin: 0; }
  #top a.signin { color: var(--text); text-decoration: none; border: 1px solid var(--eu); border-radius: 7px; padding: 4px 10px; }
  #top a:focus-visible { outline: 2px solid var(--eu); outline-offset: 1px; }
  @media (max-width: 599px) { #top .who { display: none; } }
"""


def me_page(rows: list[dict], data: Path, local: bool, refused: str | None = None, typed: dict | None = None,
            token: bool = False, who: str = "") -> bytes:
    """The list of the owner's investigations, the demos, and a form to start from a lead of one's own. `typed` is
    what the form last sent, shown again when it was refused. `who` is the right of the header, already escaped:
    who is signed in, or a button to sign in (account_bar). Every other value is escaped here."""
    e = html.escape
    typed = typed or {}
    kinds = "".join(f'<option value="{k}"{" selected" if typed.get("kind") == k else ""}>{"A GitHub owner or repository" if k == "github" else "A domain"}</option>'
                    for k in investigations.LEADS)
    limit = ("A GitHub token is set, so GitHub allows 5,000 API calls an hour." if token else
             "No GitHub token is set, so GitHub allows 60 API calls an hour from this address: listing an owner takes 1 call, "
             "downloading a repository 2." + (" Start serve.py with <code>GITHUB_TOKEN</code> set to lift that." if local else ""))
    own = f"""<form class="lead" method="post" action="/i">
<select name="kind" aria-label="Kind of lead">{kinds}</select>
<input name="value" value="{e(typed.get('value', ''))}" required maxlength="200" spellcheck="false" autocapitalize="off"
       placeholder="beverage, beverage/sovereign-stack, or example.org" aria-label="The lead">
<button class="primary" type="submit">Start</button>
</form>
<p class="note">Public repositories only. Each is downloaded when you follow it, up to 50 MB, and nothing in it is installed,
built or run. A domain's public DNS is read when you follow one of its names. {limit}</p>"""
    demos = "".join(
        f'<div class="demo"><h3>{e(d["title"])}</h3><p>{e(d["about"])}</p>'
        f'<span class="tag">A constructed example: no such company or account exists.</span>'
        f'<form method="post" action="/i"><input type="hidden" name="demo" value="{e(key)}">'
        f'<button class="primary" type="submit">Start from {e(d["value"])}</button></form></div>'
        for key, d in investigations.DEMOS.items()) + "".join(
        f'<div class="demo"><h3>{e(sim.scenario(key)["title"])}, from its connectors</h3><p>A workspace with simulated GitHub, '
        f'Cloudflare and AWS accounts, and saved Fly.io and Vercel reads. Connect them, then follow where they lead, or let the agent choose.</p>'
        f'<span class="tag">Simulated: {e(sim.scenario(key)["label"])}.</span>'
        f'<form method="get" action="/new"><input type="hidden" name="sim" value="{e(key)}">'
        f'<button class="primary" type="submit">New workspace</button></form></div>'
        for key in sim.names())
    if rows:
        body = "".join(
            f'<tr><td><a href="/i/{e(m["id"])}/">{e(m["title"])}</a></td><td>{e(lead_words(m))}</td>'
            f'<td class="n">{m["moves"]}</td><td class="n">{e(m["started"][:16].replace("T", " "))} UTC</td>'
            f'<td><form method="post" action="/i/{e(m["id"])}/delete"><button class="quiet" type="submit" '
            f'aria-label="Delete {e(m["title"])}">Delete</button></form></td></tr>'
            for m in rows)
        table = ('<table><thead><tr><th scope="col">Investigation</th><th scope="col">Lead</th><th scope="col">Moves</th>'
                 f'<th scope="col">Started</th><th scope="col"><span class="sr-only">Delete</span></th></tr></thead><tbody>{body}</tbody></table>')
    else:
        table = '<p class="note">None yet. Start one above.</p>'
    folder = data.relative_to(HERE).as_posix() + "/" if data.is_relative_to(HERE) else str(data)
    where = (f"On this machine, each investigation is a folder under <code>{e(folder)}</code>: its journal, its store, and what it read."
             if local else "")
    page = f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Your investigations · sovereign-stack</title>
<script>try {{ const t = localStorage.getItem('theme'); if (t === 'light' || t === 'dark') document.documentElement.dataset.theme = t; }} catch (e) {{}}</script>
<style>{ME_STYLE}  .sr-only {{ position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }}
</style>
</head>
<body>
<header id="top"><a class="brand" href="/">sovereign-stack</a><span class="crumb">· Your investigations</span><span class="grow"></span>{who}</header>
<main>
<h1>Build your own graph</h1>
<p class="lede">An investigation starts from one lead and grows one checked move at a time. It has a store of its own,
and it reads only what it finds and the constructed examples.</p>
{f'<p class="refused" role="alert">{e(refused)}</p>' if refused else ''}
<h2>Start from an example</h2>
<div class="demos">{demos}</div>
<h2>Start from a lead of your own</h2>
{own}
<h2>Your investigations</h2>
{table}
<p class="note" style="margin-top:14px">{where}</p>
</main>
</body>
</html>
"""
    return page.encode("utf-8")


# ---- sign-in with GitHub (users.py): the pages it adds

def account_bar(session: users.Session | None) -> str:
    """The right of /me's header when sign-in is on: who is signed in and a button to sign out, or one to sign in."""
    if session is None:
        return ('<a class="link" href="/privacy">Privacy</a>'
                '<a class="signin" href="/auth/github">Sign in with GitHub</a>')
    return (f'<span class="who">Signed in as <b>{html.escape(session.login)}</b></span>'
            '<a class="link" href="/privacy">Privacy</a>'
            '<form method="post" action="/auth/signout"><button class="quiet" type="submit">Sign out</button></form>')


def plain_page(title: str, body: str, who: str = "") -> bytes:
    """A page in /me's style. `title` is escaped here; `body` and `who` are already escaped."""
    e = html.escape
    return f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)} · sovereign-stack</title>
<script>try {{ const t = localStorage.getItem('theme'); if (t === 'light' || t === 'dark') document.documentElement.dataset.theme = t; }} catch (e) {{}}</script>
<style>{ME_STYLE}  main ul {{ margin: 0 0 10px; padding-left: 20px; max-width: 62ch; }}
  main li {{ margin: 0 0 6px; }}
  main p {{ max-width: 62ch; }}
  main a {{ color: var(--text); }}
  form.delete {{ display: flex; flex-direction: column; align-items: flex-start; gap: 10px; margin: 12px 0 10px;
                 border: 1px solid var(--line); border-radius: 10px; padding: 14px 16px; max-width: 62ch; }}
  form.delete label {{ display: flex; gap: 8px; align-items: baseline; }}
  button.danger {{ border-color: var(--out); }}
</style>
</head>
<body>
<header id="top"><a class="brand" href="/">sovereign-stack</a><span class="crumb">· <a class="link" href="/me">Your investigations</a></span><span class="grow"></span>{who}</header>
<main>
<h1>{e(title)}</h1>
{body}
</main>
</body>
</html>
""".encode("utf-8")


def setup_page(name: str, ours: bool, models: dict | None, who: str = "", tier: str | None = None) -> bytes:
    """GET /new?sim=<name>: the screen before a simulated workspace starts, with a field for the visitor's own key:
    Mistral's, Anthropic's or OpenAI's. The field has no name, so the form never sends it: a script keeps it in the
    tab's session storage, and the workspace's page sends it only with a request to start the agent or ask a question.
    `ours`: this server has a key of its own. `models`: the model each kind of key runs ({"mistral": name, "claude":
    name, "openai": name}), or None when this server takes none. `tier`: the service tier asked of OpenAI, if not the
    standard one."""
    e = html.escape
    scene = sim.scenario(name)
    if models is None:
        key = ("<p>The agent chooses the moves, and Ask answers questions, on this site's own Mistral key.</p>" if ours else
               "<p>This site runs no model. You can connect each provider and follow every move by hand.</p>")
    else:
        why = ("Optional: this site lends its own a few times a day." if ours else
               "Without one, you can still connect each provider and follow every move by hand.")
        key = f"""<h2>Your API key</h2>
<p>A key from Mistral, Anthropic or OpenAI runs the agent and Ask. {why}</p>"""
    field = "" if models is None else (
        '<input id="mistral-key" type="password" autocomplete="off" spellcheck="false" autocapitalize="off" '
        'pattern="[A-Za-z0-9_\\-]{16,256}" title="A Mistral, Anthropic or OpenAI API key" '
        'placeholder="Your Mistral, Anthropic or OpenAI key (optional)" aria-label="Your Mistral, Anthropic or OpenAI key, optional" '
        'aria-describedby="key-note">')
    note = "" if models is None else f"""<details class="note" id="key-note"><summary>Where your key goes, and the model it runs</summary><p>Your
browser keeps it for this tab only, until the tab is closed, and sends it to this site with each request to start the
agent or ask a question. This site tells whose key it is from how it starts, and sends it on to that provider's API
and nowhere else: an Anthropic key (it starts sk-ant-) to api.anthropic.com, where it runs {e(models["claude"])}; an
OpenAI key (it starts sk-) to api.openai.com, where it runs {e(models["openai"])}{f" on OpenAI's {e(tier)} tier, which is faster and which OpenAI bills at a higher rate" if tier else ""}; any other key to Mistral at
api.mistral.ai, where it runs {e(models["mistral"])}. This site holds the key in memory for that one question or that
one run of the agent, and never writes it to disk, a log or a cookie. Anthropic and OpenAI are companies in the
United States, and Mistral AI is a French company.</p></details>
""" + """<p class="note" id="key-kept" hidden>A key is kept in this tab already. Leave the field empty to use it, or paste another.</p>
<script>
(() => {
  const form = document.getElementById('new'), field = document.getElementById('mistral-key'), kept = document.getElementById('key-kept');
  try { kept.hidden = !sessionStorage.getItem('mistral-key'); } catch (e) {}
  form.addEventListener('submit', () => {
    const v = field.value.trim();
    if (v) try { sessionStorage.setItem('mistral-key', v); } catch (e) {}
    field.value = '';
  });
})();
</script>"""
    body = f"""<p class="lede">{e(scene["title"])}, from its connectors <span class="tag" title="{e(scene["label"])}">simulated</span></p>
<p>Connect its accounts, then follow where they lead, or let the agent choose. Every move, and who made it, is kept in
the workspace's Activity log.</p>
{key}
<form class="lead" id="new" method="post" action="/i">
<input type="hidden" name="sim" value="{e(name)}">
{field}
<button class="primary" type="submit">Start the workspace</button>
</form>
{note}"""
    return plain_page("New workspace", body, who)


def key_page(said: str) -> bytes:
    """The one page a site behind SITE_KEY shows without it: a field for the key. The page asked for, with its view
    in the address's fragment, is carried through so the key leads back to it."""
    note = f'<p class="said">{html.escape(said)}</p>' if said else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sovereign Stack</title><style>
body{{font:16px/1.5 system-ui,sans-serif;margin:0;min-height:100vh;display:grid;place-items:center;background:#f6f5f1;color:#1c1b19}}
form{{display:grid;gap:.6rem;width:min(20rem,90vw)}} h1{{font-size:1.1rem;margin:0}} p{{margin:0;color:#57544e}}
input{{font:inherit;padding:.55rem .7rem;border:1px solid #c9c5bc;border-radius:6px;background:#fff}}
button{{font:inherit;padding:.55rem .7rem;border:0;border-radius:6px;background:#1c1b19;color:#fff;cursor:pointer}}
.said{{color:#a33}}</style></head><body>
<form method="post" action="/key"><h1>Sovereign Stack</h1><p>This copy is private. Enter its key.</p>{note}
<input type="password" name="key" autocomplete="current-password" required autofocus aria-label="Site key">
<input type="hidden" name="next" value="/"><button>Open</button></form>
<script>document.querySelector('[name=next]').value = location.pathname + location.search + location.hash</script>
</body></html>""".encode("utf-8")


def privacy_page(who: str, session: users.Session | None, owned: int, public: bool, where: str,
                 settings: str, refused: str | None = None, bring: bool = False) -> bytes:
    """What sign-in keeps, where, for how long, and the button that deletes it. `where` is the data folder, for this
    machine; `settings` is GitHub's page of authorized apps. Every value is escaped here."""
    e = html.escape
    place = ("On one Fly.io machine in Paris (region cdg), on its disk volume, which is also in Paris." if public else
             f"On this machine, in <code>{e(where)}</code>.")
    hours = users.SESSION_SECONDS // 3600
    if session is not None:
        many = f"your {owned} investigation{'s' if owned != 1 else ''}" if owned else "the investigations you start (you have none now)"
        delete = f"""<p>This deletes {many} with everything in their folders, the row kept for your account, and every session
you have open, then signs you out. It cannot be undone.</p>
<form class="delete" method="post" action="/me/delete">
<label><input type="checkbox" name="confirm" value="yes" required> I understand that this cannot be undone</label>
<button class="danger" type="submit">Delete everything I made here</button>
</form>
<p class="note">GitHub keeps its own note that you let this site sign you in. You can revoke that on GitHub, under
<a href="{e(settings)}">Settings, Applications, Authorized OAuth Apps</a>.</p>"""
    else:
        delete = '<p>Sign in with GitHub to see what is kept for you and delete it.</p>'
    key_section = "" if not bring else """<h2>A key of your own, if you paste one</h2>
<p>The key can be Mistral's, Anthropic's or OpenAI's. Your browser keeps it in this tab's session storage until the
tab is closed, and sends it to this site with each request to start the agent or ask a question. This site uses it
only to call the API of the provider whose key it is (api.mistral.ai, api.anthropic.com or api.openai.com) for that
question or that run of the agent, and holds it in memory only while that lasts. It is never written to disk, a log or
a cookie. The question, and what the workspace's graph holds, go to that provider with it: Mistral AI is a French
company, and Anthropic and OpenAI are companies in the United States.</p>
"""
    body = f"""{f'<p class="refused" role="alert">{e(refused)}</p>' if refused else ''}
<p class="lede">This site keeps as little as it can about you, and you can delete all of it.</p>
<h2>When you sign in</h2>
<p>You sign in with your GitHub account (GitHub is owned by Microsoft). This site asks GitHub for no scopes, so it can
read only what GitHub shows anyone about your account, and it reads only two things: your account's number and your
login. It never sees your password.</p>
<h2>What is kept</h2>
<ul>
<li>Your GitHub account's numeric id and your login, when you first signed in, and when you were last seen (to the
hour). No email address, no name, nothing else from your profile.</li>
<li>Each investigation you start, in a folder of its own: the lead it started from, the moves made, its graph, the
public repositories it downloaded and the public DNS reads it made. It names its owner by your GitHub id.</li>
<li>The server's log notes each investigation started and each move made, by the investigation's id and lead, and
the path of each request that failed. It holds no login, token or cookie.</li>
</ul>
<h2>Where</h2>
<p>{place}</p>
<h2>For how long</h2>
<p>Until you delete it, with the button below. A session ends after {hours} hours, when you sign out, or when the server
restarts.</p>
<h2>Your GitHub token</h2>
<p>When you sign in, GitHub gives this site a token for your account. It is held in the server's memory with your
session, and used only to ask GitHub for the public repositories you choose to start from or follow, so that GitHub
allows 5,000 calls an hour rather than 60. It is never written to disk, a log or a cookie. Your browser holds only a
random session id, signed by the server. When the server restarts, it forgets every session and token, so everyone
is signed out; investigations stay.</p>
{key_section}<h2>Cookies</h2>
<p>Two, both HttpOnly: one for ten minutes while you sign in, and one that holds your session id. The page keeps your
choice of a light or dark theme in your browser's local storage. There are no other cookies, and no analytics.</p>
<h2>Delete everything</h2>
{delete}"""
    return plain_page("What this site keeps", body, who)


AGENT_PER_DAY = 3  # hosted: runs of the agent one person may start in a day (kept in memory until B4 keeps them)


def agent_setup(public: bool, stand_in: Path | None = None, model: str = agent.MODEL) -> tuple:
    """What lets the agent choose, here: (a function that makes the model, or None; why not, for the page, or None)."""
    if os.environ.get("AGENT", "").strip().lower() == "off":
        return None, "The agent is turned off on this server."
    if stand_in is not None:
        return (lambda: agent.Recorded(stand_in)), None
    if public and (os.environ.get("ASK_MODEL") or "").strip().lower() == "claude":
        return None, "The agent is not set up on this server."  # hosted, questions go to Mistral only (see ask_setup)
    make, why = agent.model_from(os.environ, mistral_model=model)  # ASK_MODEL: mistral, the default, or claude
    if make is None and not public:  # on this machine, an Anthropic or OpenAI key from the shell does as well
        make = agent.shell_model(os.environ, model)[1]
    if make is None:
        return None, ("The agent needs a key. " + why if not public else "The agent is not set up on this server.")
    return make, None


ASK_PER_DAY = 40    # hosted: questions one person may ask in a day, on our key
ASK_BODY = 16384    # a question, the link, and the last few questions and answers
KEY_HEADER = "X-Mistral-Key"                   # a visitor's own key (Mistral's, Anthropic's or OpenAI's: the header's name is
KEY_SHAPE = re.compile(r"[A-Za-z0-9_-]{16,256}")  # from when it was Mistral's only), sent by the page with a request that needs it
NOT_A_KEY = "That is not the shape of an API key: paste another, or forget it."
KEY_KINDS = {"mistral": "0" * 32, "claude": "sk-ant-" + "0" * 32, "openai": "sk-" + "0" * 32}  # a key of each kind, for its model's name


def visitor_setup(model: str = agent.MODEL):
    """What a visitor's own key runs: a function from the key to the model (Mistral, Claude or OpenAI, told from how
    the key starts: see agent.provider), or None when this server takes no visitor's key (BRING_KEY=off, or the agent
    or Ask turned off). The key is used for the request it came with, or the run it started, and is never printed,
    logged or written."""
    if any(os.environ.get(name, "").strip().lower() == "off" for name in ("BRING_KEY", "AGENT", "ASK")):
        return None
    return lambda key: agent.visitor_model(key, os.environ, model)


def ask_setup(public: bool, model: str = agent.MODEL) -> dict:
    """The models a question can go to here: {"mistral": make or None, "claude": make or None, "default": name}.
    ASK_MODEL chooses the default (mistral unless it says claude). Hosted, Claude is off: its key is not a secret of
    the hosted app, and the privacy page does not name Anthropic as a place a question can go."""
    if os.environ.get("ASK", "").strip().lower() == "off":
        return {"mistral": None, "claude": None, "default": None}
    makers = {"mistral": agent.model_from(os.environ, "mistral", mistral_model=model)[0],
              "claude": None if public else agent.model_from(os.environ, "claude")[0]}
    choice = (os.environ.get("ASK_MODEL") or "mistral").strip().lower()
    default = choice if makers.get(choice) else next((k for k in ("mistral", "claude") if makers[k]), None)
    if not makers["mistral"] and not public:  # on this machine, with no Mistral key: Anthropic's or OpenAI's from the shell
        kind, make = agent.shell_model(os.environ, model)
        if make is not None:
            makers[kind], default = make, kind
    return {**makers, "default": default}


def handler(store: Path, port: int, public: bool = False, relate_at: str | None = None,
            data: Path | None = None, agent_model=None, agent_off: str | None = "The agent is not set up on this server.",
            sign_in: users.SignIn | None = None, askers: dict | None = None,
            site_key: str | None = None, visitor_model=None) -> type[BaseHTTPRequestHandler]:
    feeds = {"/blast.json": Feed("what breaks", read_blast), "/map.json": Feed("the map", read_map),
             "/graph.json": Feed("the graph", read_graph)}
    rooms: dict[str, Room] = {}  # what is kept for each investigation, by its id, made when its page first asks
    main_export = threading.Lock()  # one export of the main store at a time
    agent_name = agent_model().name if agent_model else None
    agent_runs: dict[tuple[str, str], int] = {}  # hosted: (who, day) -> runs of the agent started
    site_runs: dict[str, int] = {}               # hosted: day -> runs started on the whole site
    site_per_day = int(os.environ.get("AGENT_DAILY") or 50)
    askers = askers or {"mistral": None, "claude": None, "default": None}
    asked_by: dict[tuple[str, str], int] = {}  # hosted: (who, day) -> questions asked
    asked_site: dict[str, int] = {}            # hosted: day -> questions asked on the whole site
    ask_per_site = int(os.environ.get("ASK_DAILY") or 400)
    ask_meta = f'<meta name="ask" content="{askers["default"].title()}">\n' if askers.get("default") else ""  # the page shows Ask
    # visitor_model: a function from a visitor's own key to the model it runs, or None. The page keeps the key in the
    # tab and sends it with each request to start the agent or ask a question.
    bring_names = {kind: visitor_model(key).name for kind, key in KEY_KINDS.items()} if visitor_model else None  # for their names: no call is made
    bring_name = bring_names["mistral"] if bring_names else None
    bring_tier = getattr(visitor_model(KEY_KINDS["openai"]), "tier", None) if visitor_model else None  # asked of OpenAI, if not the standard one
    ask_meta += f'<meta name="bring-key" content="{html.escape(bring_name)}">\n' if bring_name else ""
    rooms_lock = threading.Lock()

    def room_of(iid: str) -> Room:
        with rooms_lock:
            if iid not in rooms:
                rooms[iid] = Room(iid)
            return rooms[iid]
    pages = {"/": "index.template.html", "/index.html": "index.template.html",
             "/blast.html": "blast.html", "/map.html": "map.html"}  # the old addresses: redirects to a view
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    upstream = urlsplit(relate_at) if relate_at else None
    # SITE_KEY: the whole site behind one shared key, for a hosted copy that is ours alone. The browser keeps a cookie
    # that proves the key was given, never the key itself.
    unlocked = hmac.new(site_key.encode("utf-8"), b"sovereign-stack site", hashlib.sha256).hexdigest() if site_key else None
    guessing = threading.Lock()  # wrong keys wait their turn, one a second for the whole site: a short key holds too

    class Handler(BaseHTTPRequestHandler):
        def send(self, status: int, kind: str, body: bytes, **headers: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def refused(self) -> bool:
            """Asked for under another name than this machine's own: refused, unless the server is public. Behind a site
            key, anything asked without it is answered with the page that asks for it."""
            if not (public or self.headers.get("Host") in hosts):
                self.send(403, "text/plain; charset=utf-8", b"this server answers on 127.0.0.1 only\n")
                return True
            return self.locked()

        def locked(self) -> bool:
            if unlocked is None:
                return False
            path = urlsplit(self.path).path
            if path == "/healthz":  # Fly's check
                return False
            if path.startswith(sim.PREFIX + "/") and self.client_address[0] in ("127.0.0.1", "::1"):
                return False  # the readers, on this machine, asking the simulated providers
            cookies = dict(part.strip().partition("=")[::2] for part in (self.headers.get("Cookie") or "").split(";") if "=" in part)
            if hmac.compare_digest(cookies.get("site", ""), unlocked):
                return False
            if self.command == "POST" and path == "/key":
                self.unlock()
            elif self.command == "GET" and "text/html" in self.headers.get("Accept", ""):
                self.send(401, "text/html; charset=utf-8", key_page(""))
            else:
                self.send(401, "application/json; charset=utf-8", b'{"refused": "this site needs its key"}')
            return True

        def unlock(self) -> None:
            """POST /key: the site key, from the form. Right, a cookie for 30 days and back to the page asked for."""
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if not 0 <= length <= 4096:
                self.send(413, "text/plain; charset=utf-8", b"too long\n")
                return
            form = dict(parse_qsl(self.rfile.read(length).decode("utf-8", "replace")))
            if not hmac.compare_digest(form.get("key", "").strip().encode("utf-8"), site_key.encode("utf-8")):
                with guessing:
                    time.sleep(1)
                self.send(401, "text/html; charset=utf-8", key_page("That is not this site's key."))
                return
            back = form.get("next", "/")
            if not back.startswith("/") or back.startswith("//") or "\\" in back or any(c in back for c in "\r\n"):
                back = "/"
            cookie = f"site={unlocked}; Path=/; Max-Age={30 * 86400}; HttpOnly; SameSite=Lax" + ("; Secure" if public else "")
            self.send(303, "text/plain; charset=utf-8", b"", Location=back, **{"Set-Cookie": cookie})

        def wants_discovery(self) -> bool:
            """A Query API client asks for the discovery document at /; a browser asks for a page."""
            accept = self.headers.get("Accept", "")
            return upstream is not None and "application/json" in accept and "text/html" not in accept

        def forward(self) -> None:
            """Pass the request to Relate's HTTP Query API and its answer back, headers filtered both ways."""
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if not 0 <= length <= BODY or self.headers.get("Transfer-Encoding"):
                self.send(413, "application/json", b'{"errors":[{"code":"Request.TooLarge","message":"a statement of up to 64 KiB, with a Content-Length"}]}')
                return
            body = self.rfile.read(length) if length else None
            asked = {k: v for k, v in self.headers.items() if k.lower() in ASKED}
            try:
                conn = http.client.HTTPConnection(upstream.hostname, upstream.port, timeout=WAIT)
                conn.request(self.command, self.path, body=body, headers=asked)
                answer = conn.getresponse()
                data = answer.read()
                headers = [(k, v) for k, v in answer.getheaders() if k.lower() in ANSWERED]
                conn.close()
            except OSError:  # Relate is restarting (hosted/start.sh starts it again) or slow past WAIT
                self.send(503, "application/json", b'{"errors":[{"code":"Service.Unavailable","message":"the query service is starting again; try once more in a few seconds"}]}',
                          **{"Retry-After": "5"})
                return
            if self.path == "/" and self.headers.get("X-Forwarded-Proto") == "https":
                # Relate builds the discovery links from the Host it was asked under, always as http://;
                # behind a proxy that ends TLS, the address a client must use is https://
                data = data.replace(b'"http://', b'"https://')
            self.send_response(answer.status)
            for name, value in headers:
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self) -> None:
            if self.refused():
                return
            if upstream and self.path.startswith("/db/"):
                self.forward()
            elif self.path.startswith(sim.PREFIX + "/"):  # the simulated AWS: its STS and Resource Explorer are asked with POST
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    length = -1
                if not 0 <= length <= sim.BODY:
                    self.send(413, "application/json", b'{"message": "a request of up to 64 KiB, with a Content-Length"}')
                    return
                status, kind, body, headers = sim.answer(self.path, dict(self.headers), "POST", self.rfile.read(length) if length else b"")
                self.send(status, kind, body, **headers)
            elif sign_in is not None and data is not None and self.path == "/auth/signout":
                self.sign_out()
            elif sign_in is not None and data is not None and self.path == "/me/delete":
                self.delete_everything()
            elif self.path == "/ask":
                self.question(None)
            elif data is not None and (self.path == "/i" or self.path.startswith("/i/")):
                if sign_in is not None and self.session() is None:
                    self.sign_in_first()
                elif self.path.count("/") == 3 and self.path.endswith("/ask"):
                    self.question(self.path.split("/")[2])
                else:
                    self.act()
            else:
                self.send(404, "text/plain; charset=utf-8", b"not here\n")

        # ---- investigations

        def owner(self) -> str | None:
            """Whose investigations this request sees: the GitHub account signed in, as `github:<id>`, or None when
            sign-in is on and no one is (such a visitor owns nothing). Without sign-in, the one person of this machine."""
            if sign_in is None:
                return LOCAL
            session = self.session()
            return session.owner if session else None

        def token(self) -> str | None:
            """A GitHub token for this person's downloads: with sign-in, the one their sign-in gave, held in memory with
            the session; without, on this machine, GITHUB_TOKEN from the shell that started the server (as on the
            command line). Sent to GitHub, never written or printed."""
            if sign_in is not None:
                session = self.session()
                return session.token if session else None
            return None if public else os.environ.get("GITHUB_TOKEN") or None

        # ---- sign-in with GitHub (users.py)

        def session(self) -> users.Session | None:
            """The session this request's cookie names, if sign-in is on and the cookie is good."""
            if sign_in is None:
                return None
            return sign_in.session(users.cookies(self.headers.get("Cookie")).get(users.SESSION_COOKIE))

        def secure(self) -> bool:
            """The request came over HTTPS: Fly's proxy ends TLS and says so in X-Forwarded-Proto."""
            return self.headers.get("X-Forwarded-Proto") == "https"

        def account(self) -> str:
            """The right of /me's header: empty without sign-in."""
            return "" if sign_in is None else account_bar(self.session())

        def reply(self, status: int, kind: str, body: bytes, headers: list[tuple[str, str]]) -> None:
            """As send, with headers that may repeat (two Set-Cookie)."""
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for name, value in headers:
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def sign_in_first(self) -> None:
            """401 for a POST that would start, follow or delete, from a visitor who has not signed in."""
            words = "Sign in with GitHub first: an investigation belongs to the GitHub account that started it."
            if self.path == "/i":
                self.send(401, "text/html; charset=utf-8", me_page([], data, not public, words, token=False, who=self.account()))
            else:
                self.send(401, "application/json; charset=utf-8", json.dumps({"refused": words}).encode("utf-8"))

        def auth_begin(self) -> None:
            """GET /auth/github: to GitHub's authorize page, with a fresh state in a cookie only /auth/github/... sees.
            Asked under another address than the OAuth App's (127.0.0.1 for localhost, fly.dev for the domain), the
            browser is first sent there, so that the cookies are set where the callback will read them."""
            here = f"{'https' if self.secure() else 'http'}://{self.headers.get('Host', '')}"
            if here != sign_in.origin:
                self.see_other(sign_in.origin + "/auth/github")
                return
            where, state = sign_in.begin()
            self.reply(303, "text/plain; charset=utf-8", b"", [
                ("Location", where),
                ("Set-Cookie", users.cookie(users.STATE_COOKIE, state, path="/auth/github", max_age=users.STATE_SECONDS, secure=self.secure()))])

        def auth_callback(self, url) -> None:
            """GET /auth/github/callback: check the state, exchange the code, open a session, and go to /me."""
            asked = parse_qs(url.query)
            jar = users.cookies(self.headers.get("Cookie"))
            forget_state = ("Set-Cookie", users.cookie(users.STATE_COOKIE, "", path="/auth/github", max_age=0, secure=self.secure()))
            again = '<p><a href="/auth/github">Sign in again</a>, or go back to <a href="/me">your investigations</a>.</p>'
            if "error" in asked:
                self.reply(403, "text/html; charset=utf-8", plain_page("Not signed in", "<p>GitHub did not sign you in: the request "
                           "was declined. Nothing was kept.</p>" + again, self.account()), [forget_state])
                return
            if not sign_in.state_ok(jar.get(users.STATE_COOKIE), asked.get("state", [None])[0]):
                self.reply(403, "text/html; charset=utf-8", plain_page("Not signed in", "<p>This sign-in could not be checked: it "
                           f"did not start in this browser, or it took more than {users.STATE_SECONDS // 60} minutes. Nothing was "
                           "asked of GitHub, and nothing was kept.</p>" + again, self.account()), [forget_state])
                return
            try:
                session, value = sign_in.finish(asked.get("code", [""])[0])
            except users.Refused as why:
                print(f"{datetime.datetime.now():%H:%M:%S}  sign-in did not complete: {why}", file=sys.stderr, flush=True)
                self.reply(502, "text/html; charset=utf-8", plain_page("Not signed in", f"<p>The sign-in did not complete: "
                           f"{html.escape(str(why))}. Nothing was kept.</p>" + again, self.account()), [forget_state])
                return
            sign_in.sign_out(jar.get(users.SESSION_COOKIE))  # a session this browser had before ends here
            self.reply(303, "text/plain; charset=utf-8", b"", [
                ("Location", "/me"), forget_state,
                ("Set-Cookie", users.cookie(users.SESSION_COOKIE, value, max_age=users.SESSION_SECONDS, secure=self.secure()))])

        def sign_out(self) -> None:
            """POST /auth/signout: end this browser's session, and forget its token."""
            if not self.from_here():
                self.send(403, "text/plain; charset=utf-8", b"a form here is accepted only from this server's own pages\n")
                return
            sign_in.sign_out(users.cookies(self.headers.get("Cookie")).get(users.SESSION_COOKIE))
            self.reply(303, "text/plain; charset=utf-8", b"", [
                ("Location", "/me"), ("Set-Cookie", users.cookie(users.SESSION_COOKIE, "", max_age=0, secure=self.secure()))])

        def privacy(self, refused: str | None = None, status: int = 200) -> None:
            """GET /privacy: what is kept, where, for how long, and the button that deletes it."""
            session = self.session()
            owned = len(investigations.listing(data, session.owner)) if session else 0
            self.send(status, "text/html; charset=utf-8", privacy_page(self.account(), session, owned, public, str(data),
                                                                       sign_in.web + "/settings/applications", refused,
                                                                       bring=visitor_model is not None))

        def delete_everything(self) -> None:
            """POST /me/delete: every investigation the signed-in account owns, its row, and all its sessions."""
            if not self.from_here():
                self.send(403, "text/plain; charset=utf-8", b"a form here is accepted only from this server's own pages\n")
                return
            session = self.session()
            if session is None:
                self.privacy("Sign in with GitHub first: only the account that made something here can delete it.", 401)
                return
            fields = self.form()
            if fields is None:
                self.send(413, "text/plain; charset=utf-8", b"a form of up to 4 KiB, with a Content-Length\n")
                return
            if fields.get("confirm") != "yes":
                self.privacy("Nothing was deleted: tick the box to say you understand that it cannot be undone.", 400)
                return
            owned = investigations.listing(data, session.owner)
            held = []  # the move lock of each investigation that has a room: no move is made in it while it is deleted
            try:
                for meta in owned:
                    room = rooms.get(meta["id"])
                    if room is not None:
                        if room.agent_running():  # it makes its next move between two of these locks
                            self.privacy(f"Nothing was deleted: the agent is choosing moves in {meta['title']}. Stop it, "
                                         "or wait for it to end, then delete everything.", 409)
                            return
                        if not room.move.acquire(blocking=False):
                            self.privacy(f"Nothing was deleted: a move is being made in {meta['title']}. Delete everything "
                                         "when it is done.", 409)
                            return
                        held.append(room)
                for meta in owned:
                    investigations.remove(data, session.owner, meta["id"])
                    with rooms_lock:
                        rooms.pop(meta["id"], None)
            finally:
                for room in held:
                    room.move.release()
            sign_in.forget(session.github_id)
            print(f"{datetime.datetime.now():%H:%M:%S}  deleted an account's {len(owned)} investigations, its row and its sessions",
                  flush=True)
            body = (f"<p>Deleted: {len(owned)} investigation{'s' if len(owned) != 1 else ''} with everything in "
                    f"{'their folders' if len(owned) != 1 else 'its folder'}, the row kept for your account, and every session "
                    "you had open. You are signed out.</p>"
                    "<p class=\"note\">GitHub keeps its own note that you let this site sign you in. You can revoke that on "
                    f"GitHub, under <a href=\"{html.escape(sign_in.web)}/settings/applications\">Settings, Applications, "
                    "Authorized OAuth Apps</a>.</p>")
            self.reply(200, "text/html; charset=utf-8", plain_page("Everything you made here is deleted", body, account_bar(None)),
                       [("Set-Cookie", users.cookie(users.SESSION_COOKIE, "", max_age=0, secure=self.secure()))])

        def their_key(self) -> str | None:
            """The visitor's own key, from the header the page sends: None when there is none or this server takes
            none, "" when it is not the shape of a key. Used for this request only, and never printed or kept."""
            given = (self.headers.get(KEY_HEADER) or "").strip()
            if not given or visitor_model is None:
                return None
            return given if KEY_SHAPE.fullmatch(given) else ""

        def from_here(self) -> bool:
            """A form sent by this server's own pages: same origin, as the browser says."""
            site = self.headers.get("Sec-Fetch-Site")
            if site is not None and site not in ("same-origin", "none"):
                return False
            origin = self.headers.get("Origin")
            return origin is None or urlsplit(origin).netloc == self.headers.get("Host")

        def form(self) -> dict[str, str] | None:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return None
            if not 0 <= length <= FORM:
                return None
            fields = parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
            return {k: v[0] for k, v in fields.items()}

        def see_other(self, where: str) -> None:
            self.send(303, "text/plain; charset=utf-8", b"", Location=where)

        def act(self) -> None:
            """POST /i (start an investigation), POST /i/<id>/follow (make one move), POST /i/<id>/agent (let the agent
            choose), POST /i/<id>/agent/stop and POST /i/<id>/delete."""
            if not self.from_here():
                self.send(403, "text/plain; charset=utf-8", b"a form here is accepted only from this server's own pages\n")
                return
            fields = self.form()
            if fields is None:
                self.send(413, "text/plain; charset=utf-8", b"a form of up to 4 KiB, with a Content-Length\n")
                return
            if self.path == "/i":
                limit = None if not public else 5
                try:
                    if "demo" in fields:
                        meta = investigations.start_demo(data, self.owner(), fields["demo"], limit=limit)
                    elif "sim" in fields:
                        meta = investigations.start_sim(data, self.owner(), fields["sim"], limit=limit)
                    else:
                        meta = investigations.start_lead(data, self.owner(), fields.get("kind", ""), fields.get("value", "")[:200],
                                                         token=self.token(), limit=limit)
                except (investigations.Refused, github.Refused) as why:
                    self.send(409, "text/html; charset=utf-8", me_page(investigations.listing(data, self.owner()), data, not public, str(why),
                                                                         typed=fields, token=bool(self.token()), who=self.account()))
                    return
                except Exception as error:  # GitHub did not answer as it should
                    self.send(502, "text/html; charset=utf-8", me_page(investigations.listing(data, self.owner()), data, not public,
                                                                         f"GitHub did not answer as it should ({type(error).__name__}: {error}). Nothing was started.",
                                                                         typed=fields, token=bool(self.token()), who=self.account()))
                    return
                print(f"{datetime.datetime.now():%H:%M:%S}  started {meta['id']}: {meta['title']}", flush=True)
                self.see_other(f"/i/{meta['id']}/")
                return
            parts = self.path.split("/")  # ['', 'i', '<id>', 'follow', 'agent' or 'delete'], or ['', 'i', '<id>', 'agent', 'stop']
            if parts[3:4] == ["agent"] and len(parts) in (4, 5):
                self.agent(parts)
                return
            if len(parts) == 4 and parts[3] in ("connect", "disconnect"):
                self.connect(parts[2], fields.get("provider", ""), parts[3] == "disconnect")
                return
            if len(parts) == 4 and parts[3] == "follow":
                found = investigations.get(data, self.owner(), parts[2])
                if found is None:
                    self.send(404, "application/json; charset=utf-8", b'{"refused": "no such investigation here"}')
                    return
                status, answer = room_of(found[1]["id"]).follow(*found, fields.get("frontier", ""), token=self.token())
                self.send(status, "application/json; charset=utf-8", json.dumps(answer, ensure_ascii=False).encode("utf-8"))
                return
            room = rooms.get(parts[2]) if len(parts) == 4 and parts[3] == "delete" else None
            if room is not None and (room.move.locked() or room.agent_running()) and investigations.get(data, self.owner(), parts[2]):
                # the owner is checked first, so another account cannot tell that anything is under way here
                self.send(409, "text/plain; charset=utf-8", b"a move is being made in this investigation, or the agent is choosing "
                          b"them: delete it when it is done\n")
                return
            if len(parts) == 4 and parts[3] == "delete" and investigations.remove(data, self.owner(), parts[2]):
                with rooms_lock:
                    rooms.pop(parts[2], None)
                self.see_other("/me")
            else:
                self.send(404, "text/plain; charset=utf-8", b"no such investigation here\n")

        def connect(self, iid: str, provider: str, off: bool = False) -> None:
            """POST /i/<id>/connect: attach one connector to a simulated workspace. It asks the simulated provider who
            its token is, over HTTP, as a real connector would. POST /i/<id>/disconnect: detach one, and undo the moves
            that grew from it (investigations.detach). Neither while a move is being made, nor while the agent chooses."""
            def answer(status: int, body: dict) -> None:
                self.send(status, "application/json; charset=utf-8", json.dumps(body, ensure_ascii=False).encode("utf-8"))
            found = investigations.get(data, self.owner(), iid)
            if found is None:
                answer(404, {"refused": "no such investigation here"})
                return
            room = room_of(iid)
            if off and room.agent_running():
                answer(409, {"refused": "The agent is choosing moves in this workspace. Stop it, then disconnect."})
                return
            if not room.move.acquire(blocking=False):
                answer(409, {"refused": f"A move is being made in this workspace. {'Disconnect' if off else 'Connect'} when it is done."})
                return
            try:
                if off:  # the store is rebuilt: its readers wait, and are told it is finished, as after a move
                    with room.read, room.feeds["/blast.json"].lock, room.feeds["/map.json"].lock, room.feeds["/graph.json"].lock:
                        record = investigations.detach(data, self.owner(), iid, provider)
                        now = fingerprint(investigations.store_of(*found))
                        for feed in room.feeds.values():
                            feed.settled = now
                        room.frontier = None
                else:
                    record = investigations.attach(data, self.owner(), iid, provider)
            except investigations.Refused as why:
                answer(409, {"refused": str(why)})
                return
            finally:
                room.move.release()
            print(f"{datetime.datetime.now():%H:%M:%S}  {iid}: {'detached' if off else 'attached'} {provider}", flush=True)
            answer(200, {("undone" if off else "connector"): record, "connectors": investigations.connectors(data, self.owner(), iid)})

        def asker(self) -> str:
            """Whom a question counts against, hosted: the account signed in, or else the visitor's address, as Fly's
            proxy gives it. Only counted, never kept or shown."""
            session = self.session()
            return session.owner if session else "address:" + (self.headers.get("Fly-Client-IP") or self.client_address[0])

        def question(self, iid: str | None) -> None:
            """POST /ask (the main store) or /i/<id>/ask (an investigation's): one question about what is on screen, as
            JSON {question, link, pinned, history, model}.
            The answer is {text, patch, offer, by}; a model that does not answer is said, with the other one if there is
            one. No move is made, and nothing is kept: the conversation lives in the page."""
            def answer(status: int, body: dict) -> None:
                self.send(status, "application/json; charset=utf-8", json.dumps(body, ensure_ascii=False).encode("utf-8"))
            if not self.from_here():
                answer(403, {"refused": "a question here is accepted only from this server's own pages"})
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if not 0 < length <= ASK_BODY:
                answer(413, {"refused": f"a question of up to {ASK_BODY // 1024} KiB, with a Content-Length"})
                return
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                body = body if isinstance(body, dict) else {}
            except (UnicodeDecodeError, ValueError):
                answer(400, {"refused": "the question was not JSON"})
                return
            found = investigations.get(data, self.owner(), iid) if iid is not None else None
            if iid is not None and found is None:
                answer(404, {"refused": "no such investigation here"})
                return
            key = self.their_key()
            if key == "":
                answer(400, {"refused": NOT_A_KEY, "key": "refused"})
                return
            # a visitor's key answers in Mistral's place, whoever's key it is: the page asks "mistral" and sends the key
            makers = dict(askers, mistral=(lambda: visitor_model(key)) if key else askers["mistral"])
            choice = body.get("model") if body.get("model") in ("mistral", "claude") else "mistral" if key else askers["default"]
            if not key and choice == "mistral" and not makers.get("mistral") and askers["default"] == "openai":
                choice = "openai"  # this server's own key is OpenAI's (agent.shell_model), which the page cannot name
            other = next((k for k in ("mistral", "claude") if k != choice and makers.get(k)), None)
            yours = bool(key) and choice == "mistral"  # on the visitor's own key: not counted against ours
            if not choice or makers.get(choice) is None:
                answer(409, {"refused": "Questions are not set up on this server." if not choice else
                             f"{choice.title()} is not offered on this server.", "retry_with": other})
                return
            day = datetime.date.today().isoformat()
            who = self.asker()
            if public and not yours and asked_by.get((who, day), 0) >= ASK_PER_DAY:
                answer(429, {"refused": f"Ask answers at most {ASK_PER_DAY} questions a day for each person here, on our key. "
                                        "The views and Follow still work."})
                return
            if public and not yours and asked_site.get(day, 0) >= ask_per_site:
                answer(429, {"refused": "Ask has answered as many questions today as this site allows, on our key."})
                return
            if found is not None:
                folder, meta = found
                where_from, room, label_ = investigations.store_of(folder, meta), room_of(meta["id"]), meta["id"]
                facts, places = room.feeds["/blast.json"].data(where_from), room.feeds["/map.json"].data(where_from)
                try:
                    frontier = json.loads(room.frontier_answer(folder, meta, None))["entries"] or []
                except (ValueError, KeyError, TypeError):
                    frontier = []
            else:
                label_, frontier = "the main store", None
                facts, places = feeds["/blast.json"].data(store), feeds["/map.json"].data(store)
            if facts is None:
                answer(503, {"refused": "The store has not been read yet: ask again in a moment."})
                return
            link = dict(parse_qsl(str(body.get("link") or "").lstrip("#")))
            if not yours:
                asked_by[(who, day)] = asked_by.get((who, day), 0) + 1
                asked_site[day] = asked_site.get(day, 0) + 1
            model = makers[choice]()
            by = agent.label(model) + (" · on your key" if yours else "")
            try:
                done = asking.answer(model, facts, str(body.get("question") or ""), link, str(body.get("pinned") or ""),
                                     body.get("history") if isinstance(body.get("history"), list) else [],
                                     where=places, frontier=frontier)
            except ValueError as why:
                answer(400, {"refused": str(why)})
                return
            except lead.Refused as why:
                print(f"{datetime.datetime.now():%H:%M:%S}  {label_}: a question went unanswered: {why}", file=sys.stderr, flush=True)
                answer(502, {"failed": str(why), "by": by, "retry_with": other,
                             **({"key": "refused"} if isinstance(why, lead.KeyRefused) else {})})
                return
            print(f"{datetime.datetime.now():%H:%M:%S}  {label_}: answered a question: {by}, {done['tokens']} tokens"
                  + (f", showed {done['patch']}" if done["patch"] else ""), flush=True)
            answer(200, {**{k: done[k] for k in ("text", "patch", "offer")}, "by": by})

        def agent(self, parts: list[str]) -> None:
            """POST /i/<id>/agent starts the agent's run; POST /i/<id>/agent/stop asks it to stop before its next call."""
            def answer(status: int, body: dict) -> None:
                self.send(status, "application/json; charset=utf-8", json.dumps(body, ensure_ascii=False).encode("utf-8"))
            found = investigations.get(data, self.owner(), parts[2])
            if found is None:
                answer(404, {"refused": "no such investigation here"})
                return
            room = room_of(found[1]["id"])
            if len(parts) == 5:
                if parts[4] != "stop":
                    answer(404, {"refused": "not here"})
                    return
                room.stopping = True
                answer(200, {"stopping": room.agent_running()})
                return
            key = self.their_key()
            if key == "":
                answer(400, {"refused": NOT_A_KEY, "key": "refused"})
                return
            if agent_model is None and not key:
                answer(409, {"refused": agent_off})
                return
            day = datetime.date.today().isoformat()
            if key:  # on the visitor's own key: none of our limits, which count runs on ours
                try:
                    room.start_agent(*found, visitor_model(key), self.token(), yours=True)
                except Busy as why:
                    answer(409, {"refused": str(why)})
                    return
                answer(202, {"started": True, "model": room.agent["model"], "yours": True})
                return
            if public and agent_runs.get((self.owner(), day), 0) >= AGENT_PER_DAY:
                answer(429, {"refused": f"The agent runs at most {AGENT_PER_DAY} times a day for each person here, on our key. "
                                        "Follow still works, and the agent can run again tomorrow."})
                return
            if public and site_runs.get(day, 0) >= site_per_day:
                answer(429, {"refused": "The agent has run as often today as this site allows, on our key. Follow still works."})
                return
            try:
                room.start_agent(*found, agent_model(), self.token())
            except Busy as why:
                answer(409, {"refused": str(why)})
                return
            agent_runs[(self.owner(), day)] = agent_runs.get((self.owner(), day), 0) + 1
            site_runs[day] = site_runs.get(day, 0) + 1
            answer(202, {"started": True, "model": room.agent["model"], "yours": False})

        def investigation(self, url) -> None:
            """GET /i/<id>/ (the page), /i/<id>/blast.json and /i/<id>/map.json (its data), /i/<id>/frontier.json."""
            parts = url.path.split("/")  # ['', 'i', '<id>', rest]
            found = investigations.get(data, self.owner(), parts[2]) if len(parts) >= 3 else None
            if found is None:
                self.send(404, "text/plain; charset=utf-8", b"no such investigation here\n")
                return
            folder, meta = found
            rest = "/".join(parts[3:]) if len(parts) > 3 else None
            if rest is None:  # the page's own fetches are relative, so it must be asked for under its folder
                self.send(301, "text/plain; charset=utf-8", b"", Location=f"/i/{meta['id']}/")
            elif rest in ("", "index.html"):
                e = html.escape
                said = '<span class="aside"> · constructed example</span>' if meta.get("demo") or meta.get("sim") else ""
                whole = f'{meta["title"]}, started from {lead_words(meta)}' + (" (a constructed example)" if meta.get("demo") or meta.get("sim") else "")
                self.send(200, "text/html; charset=utf-8", shell(
                    crumb=f'<span class="crumb" title="{e(whole)}">· <b>{e(meta["title"])}</b>{said}</span>',
                    right='<button type="button" class="build" id="activity-open" aria-expanded="false" aria-controls="activity" hidden>Activity</button>'
                          '<a class="build" href="export" download title="A zip of its journal, its Relate store and the graph in Cypher">Export</a>'
                          '<a class="build" href="/me">Your investigations</a>', title=e(meta["title"]),
                    head=f'<meta name="investigation" content="{e(meta["title"])}">\n' + ask_meta))
            elif "/" + rest in feeds:
                have = parse_qs(url.query).get("have", [None])[0]
                answer = room_of(meta["id"]).feeds["/" + rest].answer(investigations.store_of(folder, meta), have)
                self.send(200, "application/json; charset=utf-8", answer.encode("utf-8"))
            elif rest == "frontier.json":
                have = parse_qs(url.query).get("have", [None])[0]
                self.send(200, "application/json; charset=utf-8",
                          room_of(meta["id"]).frontier_answer(folder, meta, have, None if agent_model else agent_off, agent_name,
                                                              bring_name, bring_names).encode("utf-8"))
            elif rest == "export":
                self.export(folder, meta)
            elif rest == "activity.json":  # read without waiting for a move: a line half written is asked for again
                try:
                    events = investigations.activity(folder, meta)
                except (ValueError, OSError) as why:
                    self.send(503, "application/json; charset=utf-8", json.dumps({"trouble": str(why)}).encode("utf-8"))
                    return
                self.send(200, "application/json; charset=utf-8", json.dumps({"events": events}, ensure_ascii=False).encode("utf-8"))
            elif rest == "favicon.ico":
                self.send(204, "image/x-icon", b"")
            else:
                self.send(404, "text/plain; charset=utf-8", b"not here\n")

        def export_main(self) -> None:
            """GET /export: the store the main page reads, as a zip: the store itself and graph.cypher. One at a
            time: each copies the whole store."""
            if not main_export.acquire(timeout=60):
                self.send(409, "text/plain; charset=utf-8", b"another export is being made: try again in a minute\n")
                return
            try:
                filename, body = export.bundle(None, {"title": store.stem if store.stem != "stack" else "sovereign-stack"}, store)
            except (export.Failed, OSError, subprocess.SubprocessError) as why:
                self.send(500, "text/plain; charset=utf-8", f"the export failed: {why}\n".encode("utf-8"))
                return
            finally:
                main_export.release()
            print(f"{datetime.datetime.now():%H:%M:%S}  {store.name}: exported, {len(body):,} bytes", flush=True)
            self.send(200, "application/zip", body, **{"Content-Disposition": f'attachment; filename="{filename}"'})

        def export(self, folder: Path, meta: dict) -> None:
            """GET /i/<id>/export: the workspace as a zip (export.py). Made between moves, never during one."""
            room = room_of(meta["id"])
            if not room.move.acquire(timeout=60):
                self.send(409, "text/plain; charset=utf-8", b"a move is being made here: export when it is done\n")
                return
            try:
                filename, body = export.bundle(folder, meta, investigations.store_of(folder, meta))
            except (export.Failed, OSError, subprocess.SubprocessError) as why:
                self.send(500, "text/plain; charset=utf-8", f"the export failed: {why}\n".encode("utf-8"))
                return
            finally:
                room.move.release()
            print(f"{datetime.datetime.now():%H:%M:%S}  {meta['id']}: exported, {len(body):,} bytes", flush=True)
            investigations.note(folder, "export", bytes=len(body), file=filename)
            self.send(200, "application/zip", body, **{"Content-Disposition": f'attachment; filename="{filename}"'})

        do_DELETE = do_POST  # an explicit transaction is rolled back with DELETE /db/<name>/query/v2/tx/<id>

        def do_OPTIONS(self) -> None:  # a browser's preflight before a cross-origin query: Relate answers it
            if self.refused():
                return
            if upstream and (self.path.startswith("/db/") or self.path == "/"):
                self.forward()
            else:
                self.send(404, "text/plain; charset=utf-8", b"not here\n")

        def welcome(self) -> None:
            """GET /welcome: the splash page, drawn from the last good read of the store."""
            where, facts = feeds["/map.json"].data(store), feeds["/blast.json"].data(store)
            try:
                totals = splash.counts(store)
            except Exception:  # a store being written: the page says less, and still draws
                totals = None
            self.send(200, "text/html; charset=utf-8", splash.page(where, (facts or {}).get("questions", []), totals, lead=data is not None))

        def do_GET(self) -> None:
            url = urlsplit(self.path)
            if self.refused():
                pass
            elif upstream and (url.path.startswith("/db/") or (url.path == "/" and self.wants_discovery())):
                self.forward()
            elif data is not None and url.path in ("/", "/index.html"):
                self.send(200, "text/html; charset=utf-8", shell(right=EXPORT_LINK + '<a class="build" href="/me">Build your own</a>', head=ask_meta))
            elif ask_meta and url.path in ("/", "/index.html"):
                page = (HERE / "index.template.html").read_text(encoding="utf-8")
                self.send(200, "text/html; charset=utf-8", page.replace("</head>", ask_meta + "</head>", 1).encode("utf-8"))
            elif url.path == "/welcome":  # the splash: the same map and questions the page itself draws, baked in
                self.welcome()
            elif data is not None and url.path == "/new":
                name = parse_qs(url.query).get("sim", [""])[0]
                if name not in sim.names():
                    self.send(303, "text/plain; charset=utf-8", b"", Location="/me")
                else:
                    self.send(200, "text/html; charset=utf-8", setup_page(name, agent_model is not None, bring_names, self.account(), bring_tier))
            elif data is not None and url.path == "/me":
                self.send(200, "text/html; charset=utf-8", me_page(investigations.listing(data, self.owner()), data, not public,
                                                                   token=bool(self.token()), who=self.account()))
            elif sign_in is not None and data is not None and url.path == "/auth/github":
                self.auth_begin()
            elif sign_in is not None and data is not None and url.path == "/auth/github/callback":
                self.auth_callback(url)
            elif sign_in is not None and data is not None and url.path == "/privacy":
                self.privacy()
            elif data is not None and url.path.startswith("/i/"):
                self.investigation(url)
            elif url.path in pages:  # the template as it is (with no data baked in, the page asks for it), or an old address
                self.send(200, "text/html; charset=utf-8", (HERE / pages[url.path]).read_bytes())
            elif url.path in feeds:
                have = parse_qs(url.query).get("have", [None])[0]
                self.send(200, "application/json; charset=utf-8", feeds[url.path].answer(store, have).encode("utf-8"))
            elif url.path == "/export":
                self.export_main()
            elif url.path == "/favicon.ico":
                self.send(204, "image/x-icon", b"")
            elif url.path == "/healthz":
                self.send(200, "text/plain; charset=utf-8", b"ok\n")
            elif url.path.startswith(sim.PREFIX + "/"):  # the simulated providers, read by the readers as the real ones are
                status, kind, body, headers = sim.answer(self.path, dict(self.headers))
                self.send(status, kind, body, **headers)
            else:
                self.send(404, "text/plain; charset=utf-8", b"not here\n")

        def log_message(self, format: str, *args) -> None:  # a poll every few seconds: only what goes wrong is printed
            if args and str(args[1] if len(args) > 1 else "").startswith(("4", "5")):
                sys.stderr.write("%s  %s\n" % (self.log_date_time_string(), format % args))

    for feed in feeds.values():  # the first read of a large store takes seconds: begin it before a page asks
        threading.Thread(target=feed.answer, args=(store, None), daemon=True).start()
    return Handler


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--store", type=Path, help="the store to follow (default: the first of " + ", ".join(DEFAULTS) + " that is there)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1",
                    help="the address to listen on (default 127.0.0.1); any other makes the server public: see the note above")
    ap.add_argument("--relate", metavar="URL",
                    help="forward Neo4j's Query API to this `relate serve --http` (for example http://127.0.0.1:7474)")
    ap.add_argument("--data", type=Path, nargs="?", const=HERE / "investigations", metavar="DIR",
                    help="turn on investigations, each a folder under DIR (default: investigations/); beyond this machine, "
                         "only with sign-in with GitHub (GITHUB_CLIENT_ID, GITHUB_CLIENT_SECRET, SESSION_KEY)")
    ap.add_argument("--url", default=os.environ.get("PUBLIC_URL") or None, metavar="URL",
                    help="with sign-in: the address the GitHub OAuth App's callback is on, such as https://stack.beverage.me "
                         "(default: PUBLIC_URL, else http://localhost:PORT on this machine)")
    ap.add_argument("--github", default=users.WEB, metavar="URL",
                    help=f"where sign-in sends the browser and exchanges the code (default {users.WEB}); a test points it at a stand-in")
    ap.add_argument("--github-api", default=users.API, metavar="URL",
                    help=f"where sign-in asks who signed in (default {users.API}); a test points it at a stand-in")
    ap.add_argument("--agent-model", default=agent.MODEL, help=f"the Mistral model that chooses moves (default {agent.MODEL}); "
                    "MISTRAL_API_KEY in the shell turns the agent on, AGENT=off turns it off")
    ap.add_argument("--agent-stand-in", type=Path, metavar="JOURNAL",
                    help="no model: the agent replays a recorded run's moves in order, to try the page without a key (this machine only)")
    args = ap.parse_args()
    store = args.store or next((HERE / name for name in DEFAULTS if (HERE / name).exists()), HERE / DEFAULTS[-1])
    try:
        public = not ipaddress.ip_address(args.host).is_loopback
    except ValueError:  # a name, not an address
        public = args.host != "localhost"
    data = args.data.resolve() if args.data is not None else None
    site_key = (os.environ.get("SITE_KEY") or "").strip() or None
    try:
        sign_in = users.configure(os.environ, public, data, args.port, url=args.url, web=args.github, api=args.github_api,
                                  keyed=bool(site_key))
    except users.Unconfigured as why:
        sys.exit(str(why))
    if data is not None:
        data.mkdir(parents=True, exist_ok=True)
    if args.agent_stand_in is not None and public:
        sys.exit("--agent-stand-in is for this machine only")
    model, off = agent_setup(public, args.agent_stand_in.resolve() if args.agent_stand_in else None, args.agent_model)
    askers = ask_setup(public, args.agent_model)
    visitor = visitor_setup(args.agent_model)
    sim.serve_at(f"http://127.0.0.1:{args.port}{sim.PREFIX}")  # the readers reach the simulated providers here, from this machine
    server = ThreadingHTTPServer((args.host, args.port), handler(store.resolve(), args.port, public, args.relate, data,
                                                                  agent_model=model, agent_off=off, sign_in=sign_in, askers=askers,
                                                                  site_key=site_key, visitor_model=visitor))
    shown = "127.0.0.1" if not public else args.host
    print(f"following {store}" + ("" if store.exists() else " (not there yet)"))
    if public:
        print(f"  listening on {args.host}:{args.port}, answering under any name"
              + (", behind its site key" if site_key else ""), flush=True)
    print(f"  where it runs  http://{shown}:{args.port}/#view=where")
    print(f"  what breaks    http://{shown}:{args.port}/#view=breaks", flush=True)
    if args.relate:
        print(f"  Query API      http://{shown}:{args.port}/db/neo4j/query/v2, forwarded to {args.relate}", flush=True)
    if data is not None:
        print(f"  investigations {sign_in.origin if sign_in else f'http://{shown}:{args.port}'}/me, kept in {data}", flush=True)
        print(f"  the agent      {agent.label(model()) if model else off}", flush=True)
        print(f"  Ask            " + (", ".join(f"{k}{' (the default)' if k == askers['default'] else ''}" for k in ("mistral", "claude", "openai")
                                                  if askers.get(k)) or "off: no key for Mistral, Claude or OpenAI"), flush=True)
        print(f"  a visitor's key " + ("taken, for one request or one run: " + ", ".join(
                                           agent.label(visitor(key)).replace(" · ", " ") + (f" ({visitor(key).tier} tier)" if getattr(visitor(key), "tier", None) else "")
                                           for key in KEY_KINDS.values()) if visitor
                                      else "not taken (BRING_KEY, AGENT or ASK is off)"), flush=True)
    if sign_in is not None:
        print(f"  sign-in        with GitHub at {sign_in.web}, callback {sign_in.callback}; users kept in {sign_in.db}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
