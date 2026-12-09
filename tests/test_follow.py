"""Follow, over HTTP: serve.py --data, asked the way the page asks, grows the graph the recorded run did.

    uv run python -m unittest tests.test_follow

Standard library only. The server runs in a thread on a free port of 127.0.0.1, over a temporary folder.
"""
from __future__ import annotations

import http.client
import json
import socket
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import investigations  # noqa: E402
import lead  # noqa: E402
import serve  # noqa: E402

RECORDED = lead.ROOT / "runs" / "praxanto-domain.jsonl"


class FollowOverHTTP(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        handler = serve.handler(self.data / "no-store.rl", self.port, data=self.data)
        self.server = ThreadingHTTPServer(("127.0.0.1", self.port), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.origin = f"http://127.0.0.1:{self.port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def ask(self, method: str, path: str, form: dict | None = None, origin: str | None = None) -> tuple[int, dict, bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        headers = {"Origin": origin or self.origin}
        body = None
        if form is not None:
            body = urlencode(form)
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        conn.request(method, path, body=body, headers=headers)
        res = conn.getresponse()
        out = (res.status, dict(res.getheaders()), res.read())
        conn.close()
        return out

    def start(self) -> str:
        status, headers, _ = self.ask("POST", "/i", {"demo": "praxanto"})
        self.assertEqual(status, 303)
        return headers["Location"]  # /i/<id>/

    def test_following_the_recorded_moves_from_the_page_grows_the_recorded_graph(self) -> None:
        page = self.start()
        for move in (e for e in lead.read_journal(RECORDED) if e["op"] == "move"):
            status, _, body = self.ask("GET", page + "frontier.json")
            self.assertEqual(status, 200)
            on = {e["id"]: e for e in json.loads(body)["entries"]}
            self.assertTrue(on[move["frontier"]]["follow"], move["frontier"])
            self.assertNotIn("command", on[move["frontier"]])  # no command lines or paths of this machine go to the page
            status, _, body = self.ask("POST", page + "follow", {"frontier": move["frontier"]})
            self.assertEqual(status, 200, body)
            self.assertEqual(json.loads(body)["id"], move["id"])
        folder, meta = investigations.get(self.data, "local", page.split("/")[2])
        grown = lead.counts(investigations.store_of(folder, meta))
        replayed = lead.replay(RECORDED, self.data / "replay.live", world=investigations.world(folder))["counts"]
        for key in ("nodes", "relationships", "repos", "questions"):
            self.assertEqual(grown[key], replayed[key], key)

    def test_what_follow_refuses(self) -> None:
        page = self.start()
        status, _, _ = self.ask("POST", page + "follow", {"frontier": "zone:praxanto.example"}, origin="https://elsewhere.example")
        self.assertEqual(status, 403)
        status, _, body = self.ask("POST", page + "follow", {"frontier": "zone:not-on-the-frontier.example"})
        self.assertEqual(status, 409)
        self.assertIn("not on this investigation's frontier", json.loads(body)["refused"])
        status, _, _ = self.ask("POST", "/i/ffffffffffff/follow", {"frontier": "zone:praxanto.example"})
        self.assertEqual(status, 404)
        status, _, body = self.ask("GET", page + "frontier.json")
        self.assertEqual([e["id"] for e in json.loads(body)["entries"]], ["zone:praxanto.example"])  # nothing was moved
        version = json.loads(body)["version"]
        status, _, body = self.ask("GET", page + f"frontier.json?have={version}")
        self.assertIsNone(json.loads(body)["entries"])  # unchanged: the page keeps what it has

    def test_a_lead_of_ones_own_is_checked_before_anything_is_asked(self) -> None:
        """Names are checked here, with no network: a bad one is refused and shown again in the form."""
        for kind, value in (("github", "not/a/name/at/all"), ("github", "https://gitlab.com/x/y"), ("host", "not a host"), ("host", "localhost"),
                            ("ftp", "example.org")):
            status, _, body = self.ask("POST", "/i", {"kind": kind, "value": value})
            self.assertEqual(status, 409, (kind, value))
            if kind in ("github", "host"):
                self.assertIn(f'value="{value}"'.replace("/", "/"), body.decode("utf-8"))
        self.assertEqual(list(self.data.iterdir()), [])  # nothing was started

    def test_a_domain_starts_without_a_lookup(self) -> None:
        status, headers, _ = self.ask("POST", "/i", {"kind": "host", "value": "Example.org."})
        self.assertEqual(status, 303)
        status, _, body = self.ask("GET", headers["Location"] + "frontier.json")
        entries = json.loads(body)["entries"]
        self.assertEqual([e["id"] for e in entries if e["follow"]], ["host:example.org"])  # the zone waits for a Cloudflare read (A5)


if __name__ == "__main__":
    unittest.main()
