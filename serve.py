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
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import http.client
import ipaddress
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import relate

import blast
import map as map_page  # the data of Where it runs, not the built-in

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

    def answer(self, store: Path, have: str | None) -> str:
        with self.lock:
            now = fingerprint(store)
            changed = max((mtime for _, mtime, _ in now), default=None) if now else None
            still = time.time() - changed / 1e9 if changed else None  # how long the store has been left alone
            trouble = note = None
            if now is None:
                trouble, note = "missing", f"{store.name} is not there"
            elif now != self.seen and self.body is not None and still is not None and still < STILL:
                trouble, note = "writing", f"{store.name} is being written"
            elif now != self.seen:
                try:
                    data, moves = self.read(store), read_moves(store)
                except Exception as error:  # being written, half written, or not a store: keep the last good read
                    locked = isinstance(error, relate.exceptions.OperationalError) and "lock" in str(error).lower()
                    trouble, note = "locked" if locked else "failed", f"{type(error).__name__}: {error}"
                else:
                    if len(data["repos"]) < self.repos and still is not None and still < SETTLED:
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


def handler(store: Path, port: int, public: bool = False, relate_at: str | None = None) -> type[BaseHTTPRequestHandler]:
    feeds = {"/blast.json": Feed("what breaks", read_blast), "/map.json": Feed("the map", read_map)}
    pages = {"/": "index.template.html", "/index.html": "index.template.html",
             "/blast.html": "blast.html", "/map.html": "map.html"}  # the old addresses: redirects to a view
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    upstream = urlsplit(relate_at) if relate_at else None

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
            """Asked for under another name than this machine's own: refused, unless the server is public."""
            if public or self.headers.get("Host") in hosts:
                return False
            self.send(403, "text/plain; charset=utf-8", b"this server answers on 127.0.0.1 only\n")
            return True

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
            else:
                self.send(404, "text/plain; charset=utf-8", b"not here\n")

        do_DELETE = do_POST  # an explicit transaction is rolled back with DELETE /db/<name>/query/v2/tx/<id>

        def do_OPTIONS(self) -> None:  # a browser's preflight before a cross-origin query: Relate answers it
            if self.refused():
                return
            if upstream and (self.path.startswith("/db/") or self.path == "/"):
                self.forward()
            else:
                self.send(404, "text/plain; charset=utf-8", b"not here\n")

        def do_GET(self) -> None:
            url = urlsplit(self.path)
            if self.refused():
                pass
            elif upstream and (url.path.startswith("/db/") or (url.path == "/" and self.wants_discovery())):
                self.forward()
            elif url.path in pages:  # the template as it is (with no data baked in, the page asks for it), or an old address
                self.send(200, "text/html; charset=utf-8", (HERE / pages[url.path]).read_bytes())
            elif url.path in feeds:
                have = parse_qs(url.query).get("have", [None])[0]
                self.send(200, "application/json; charset=utf-8", feeds[url.path].answer(store, have).encode("utf-8"))
            elif url.path == "/favicon.ico":
                self.send(204, "image/x-icon", b"")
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
    args = ap.parse_args()
    store = args.store or next((HERE / name for name in DEFAULTS if (HERE / name).exists()), HERE / DEFAULTS[-1])
    try:
        public = not ipaddress.ip_address(args.host).is_loopback
    except ValueError:  # a name, not an address
        public = args.host != "localhost"
    server = ThreadingHTTPServer((args.host, args.port), handler(store.resolve(), args.port, public, args.relate))
    shown = "127.0.0.1" if not public else args.host
    print(f"following {store}" + ("" if store.exists() else " (not there yet)"))
    if public:
        print(f"  listening on {args.host}:{args.port}, answering under any name", flush=True)
    print(f"  what breaks    http://{shown}:{args.port}/#view=breaks")
    print(f"  where it runs  http://{shown}:{args.port}/#view=where", flush=True)
    if args.relate:
        print(f"  Query API      http://{shown}:{args.port}/db/neo4j/query/v2, forwarded to {args.relate}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
