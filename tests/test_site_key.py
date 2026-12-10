"""SITE_KEY: the whole site behind one shared key, for the hosted copy that is ours alone."""
from __future__ import annotations

import http.client
import socket
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

import serve
import users

KEY = "a-test-site-key"


class SiteKey(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data = Path(tmp.name)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        handler = serve.handler(data / "no-store.rl", self.port, data=data, site_key=KEY)
        server = ThreadingHTTPServer(("127.0.0.1", self.port), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def ask(self, method: str, path: str, body: str | None = None, **headers: str) -> http.client.HTTPResponse:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        if body is not None:
            headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
        conn.request(method, path, body=body, headers=headers)
        res = conn.getresponse()
        res.text = res.read().decode("utf-8")
        conn.close()
        return res

    def unlock(self, key: str = KEY, back: str = "/me") -> http.client.HTTPResponse:
        return self.ask("POST", "/key", f"key={key}&next={back}")

    def test_without_the_key_a_page_asks_for_it_and_nothing_else_is_given(self) -> None:
        page = self.ask("GET", "/me", Accept="text/html")
        self.assertEqual(page.status, 401)
        self.assertIn('action="/key"', page.text)
        self.assertEqual(self.ask("GET", "/map.json").status, 401)
        self.assertEqual(self.ask("POST", "/i", "demo=praxanto").status, 401)
        self.assertEqual(self.ask("GET", "/healthz").text, "ok\n")  # Fly's check needs no key

    def test_the_key_gives_a_cookie_that_opens_the_site(self) -> None:
        wrong = self.unlock("not-it")
        self.assertEqual(wrong.status, 401)
        self.assertIn("That is not this site", wrong.text)
        right = self.unlock()
        self.assertEqual((right.status, right.getheader("Location")), (303, "/me"))
        cookie = right.getheader("Set-Cookie")
        self.assertIn("HttpOnly", cookie)
        self.assertNotIn(KEY, cookie)  # what the browser keeps proves the key was given; it is not the key
        self.assertEqual(self.ask("GET", "/me", Cookie=cookie.split(";")[0]).status, 200)

    def test_the_way_back_stays_on_this_site(self) -> None:
        for elsewhere in ("//example.com/", "https://example.com/", "/%0d%0aSet-Cookie:x=1"):
            self.assertEqual(self.unlock(back=elsewhere).getheader("Location"), "/", elsewhere)

    def test_a_keyed_public_site_keeps_investigations_without_sign_in(self) -> None:
        with self.assertRaises(users.Unconfigured):
            users.configure({}, True, Path("/tmp/x"), 8080)
        self.assertIsNone(users.configure({}, True, Path("/tmp/x"), 8080, keyed=True))


if __name__ == "__main__":
    unittest.main()
