"""Sign-in with GitHub, over HTTP, against a stand-in for GitHub on 127.0.0.1: nothing is asked of github.com.

    uv run python -m unittest tests.test_users

serve.py runs in a thread on a free port of 127.0.0.1, over a temporary folder, with sign-in pointed at the stand-in
(tests/github_standin.py). Everything it prints is caught, to check that no token reaches it. Standard library only.
"""
from __future__ import annotations

import contextlib
import http.client
import io
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlencode, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import investigations  # noqa: E402
import lead  # noqa: E402
import serve  # noqa: E402
import users  # noqa: E402
from lead import agent  # noqa: E402
from tests.github_standin import StandIn  # noqa: E402

CLIENT_ID = "standin-client-id"
CLIENT_SECRET = "standin-client-secret-3c9e-never-written"  # constructed; it opens nothing
KEY = "test-session-key-a8f1c2e94b7d4e0f9a6c3b2d1e8f7a6c"  # constructed, 49 characters


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Clock:
    """The time sign-in reads: now, until a test moves it on."""

    def __init__(self) -> None:
        self.at = time.time()

    def __call__(self) -> float:
        return self.at


class Browser:
    """One browser: its own cookies, sent back by path as a browser sends them, to the site under the name it is given."""

    def __init__(self, port: int, host: str = "localhost") -> None:
        self.port, self.host = port, host
        self.jar: dict[str, tuple[str, str]] = {}  # name -> (value, path)
        self.seen: list[str] = []                  # every Set-Cookie this browser was sent

    def cookie_header(self, path: str) -> str:
        return "; ".join(f"{name}={value}" for name, (value, where) in self.jar.items()
                         if where == "/" or path == where or path.startswith(where + "/"))

    def ask(self, method: str, path: str, form: dict | None = None, origin: str | None = None,
            headers: dict | None = None) -> tuple[int, dict, bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        sent = {"Host": f"{self.host}:{self.port}", "Origin": origin or f"http://{self.host}:{self.port}", **(headers or {})}
        jar = self.cookie_header(urlsplit(path).path)
        if jar:
            sent["Cookie"] = jar
        body = None
        if form is not None:
            body = urlencode(form)
            sent["Content-Type"] = "application/x-www-form-urlencoded"
        conn.request(method, path, body=body, headers=sent)
        res = conn.getresponse()
        got = res.getheaders()
        out = (res.status, {k: v for k, v in got if k != "Set-Cookie"}, res.read())
        conn.close()
        for name, value in got:
            if name == "Set-Cookie":
                self.seen.append(value)
                first, *attrs = [p.strip() for p in value.split(";")]
                key, _, val = first.partition("=")
                where = next((a[5:] for a in attrs if a.startswith("Path=")), "/")
                if "Max-Age=0" in attrs:
                    self.jar.pop(key, None)
                else:
                    self.jar[key] = (val, where)
        return out


class SignInCase(unittest.TestCase):
    """serve.py with --data and sign-in, and the stand-in for GitHub."""

    url_scheme = "http"
    agent_model = None  # a function that makes the agent's model, for the cases that let it choose

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"
        self.data.mkdir()
        self.github = StandIn(CLIENT_ID, CLIENT_SECRET).start()
        self.port = free_port()
        self.clock = Clock()
        self.out = io.StringIO()  # everything the server prints
        self.quiet = contextlib.ExitStack()
        self.quiet.enter_context(contextlib.redirect_stdout(self.out))
        self.quiet.enter_context(contextlib.redirect_stderr(self.out))
        self.sign_in = users.SignIn(self.data / "app.sqlite", CLIENT_ID, CLIENT_SECRET, KEY,
                                    f"{self.url_scheme}://localhost:{self.port}", web=self.github.url, api=self.github.url,
                                    clock=self.clock)
        handler = serve.handler(self.data / "no-store.rl", self.port, data=self.data, sign_in=self.sign_in,
                                agent_model=self.agent_model, agent_off=None if self.agent_model else "off in this test")
        self.server = ThreadingHTTPServer(("127.0.0.1", self.port), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.browsers: list[Browser] = []

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.github.stop()
        self.quiet.close()
        self.tmp.cleanup()

    def browser(self, host: str = "localhost") -> Browser:
        b = Browser(self.port, host)
        self.browsers.append(b)
        return b

    def authorize(self, b: Browser, headers: dict | None = None) -> dict[str, str]:
        """GET /auth/github in `b`: the query it sends the browser to GitHub with."""
        status, headers, _ = b.ask("GET", "/auth/github", headers=headers)
        self.assertEqual(status, 303)
        where = urlsplit(headers["Location"])
        self.assertEqual(f"{where.scheme}://{where.netloc}{where.path}", self.github.url + "/login/oauth/authorize")
        return {k: v[0] for k, v in parse_qs(where.query).items()}

    def at_github(self, query: dict[str, str], login: str) -> str:
        """The stand-in's authorize page, answered as `login`: the callback path and query it sends the browser back to."""
        conn = http.client.HTTPConnection("127.0.0.1", int(self.github.url.rsplit(":", 1)[1]), timeout=10)
        conn.request("GET", "/login/oauth/authorize?" + urlencode({**query, "as": login}))
        res = conn.getresponse()
        res.read()
        conn.close()
        self.assertEqual(res.status, 302)
        back = urlsplit(res.getheader("Location"))
        self.assertEqual(back.netloc, f"localhost:{self.port}")
        return f"{back.path}?{back.query}"

    def sign_in_as(self, b: Browser, login: str, headers: dict | None = None) -> None:
        status, answer, _ = b.ask("GET", self.at_github(self.authorize(b, headers), login), headers=headers)
        self.assertEqual(status, 303, self.out.getvalue()[-2000:])
        self.assertEqual(answer["Location"], "/me")
        self.assertIn(users.SESSION_COOKIE, b.jar)

    def me(self, b: Browser) -> str:
        status, _, body = b.ask("GET", "/me")
        self.assertEqual(status, 200)
        return body.decode("utf-8")

    def start_demo(self, b: Browser) -> str:
        status, headers, body = b.ask("POST", "/i", {"demo": "praxanto"})
        self.assertEqual(status, 303, body)
        return headers["Location"]  # /i/<id>/


class Slow(agent.Recorded):
    """The recorded Praxanto moves, one every 0.4 seconds: long enough to act while the agent runs."""

    def chat(self, messages, tools):
        time.sleep(0.4)
        return super().chat(messages, tools)


class WhileTheAgentRuns(SignInCase):
    agent_model = staticmethod(lambda: Slow(lead.ROOT / "runs" / "praxanto-domain.jsonl"))

    def test_nothing_is_deleted_under_the_agent_and_no_one_else_learns_it_runs(self) -> None:
        alice, bob = self.browser(), self.browser()
        self.sign_in_as(alice, "alice-example")
        self.sign_in_as(bob, "bob-example")
        mine = self.start_demo(alice)
        self.assertEqual(alice.ask("POST", mine + "agent", {})[0], 202)
        self.assertEqual(bob.ask("POST", mine + "agent", {})[0], 404)
        self.assertEqual(bob.ask("POST", mine + "delete", {})[0], 404)  # not 409: bob is not told anything runs there
        self.assertEqual(alice.ask("POST", mine + "delete", {})[0], 409)
        status, _, body = alice.ask("POST", "/me/delete", {"confirm": "yes"})
        self.assertEqual(status, 409)
        self.assertIn("the agent is choosing moves", body.decode("utf-8"))
        self.assertEqual(alice.ask("GET", mine)[0], 200)
        self.assertEqual(alice.ask("POST", mine + "agent/stop", {})[0], 200)
        for _ in range(40):
            run = json.loads(alice.ask("GET", mine + "frontier.json")[2])["agent"]
            if not run["running"]:
                break
            time.sleep(0.25)
        self.assertEqual(run["ended"], "stopped by the person watching")
        self.assertEqual(alice.ask("POST", "/me/delete", {"confirm": "yes"})[0], 200)  # the page that says it is gone
        self.assertEqual(alice.ask("GET", mine)[0], 404)


class SignInOverHTTP(SignInCase):
    def test_sign_in_start_sign_out_find_it_again_and_delete_everything(self) -> None:
        """The plan's test (B3): sign in, see /me, start, sign out, sign in again and find it, delete everything."""
        alice = self.browser()
        page = self.me(alice)
        self.assertIn("Sign in with GitHub", page)
        self.assertNotIn("Signed in as", page)
        status, _, body = alice.ask("POST", "/i", {"demo": "praxanto"})
        self.assertEqual(status, 401)
        self.assertIn("Sign in with GitHub first", body.decode("utf-8"))
        self.assertEqual([p.name for p in self.data.iterdir() if p.is_dir()], [])  # nothing was started

        self.sign_in_as(alice, "alice-example")
        self.assertIn("Signed in as <b>alice-example</b>", self.me(alice))
        alice_id = self.github.id_of("alice-example")
        mine = self.start_demo(alice)
        iid = mine.split("/")[2]
        self.assertEqual(alice.ask("GET", mine)[0], 200)
        self.assertEqual(alice.ask("GET", mine + "frontier.json")[0], 200)
        self.assertEqual(investigations.get(self.data, f"github:{alice_id}", iid)[1]["owner"], f"github:{alice_id}")
        self.assertIn(iid, self.me(alice))

        kept = alice.jar[users.SESSION_COOKIE][0]
        status, headers, _ = alice.ask("POST", "/auth/signout", {})
        self.assertEqual((status, headers["Location"]), (303, "/me"))
        self.assertNotIn(users.SESSION_COOKIE, alice.jar)
        self.assertEqual(alice.ask("GET", mine)[0], 404)
        self.assertNotIn(iid, self.me(alice))
        old = self.browser()
        old.jar[users.SESSION_COOKIE] = (kept, "/")  # the cookie kept from before the sign-out: it opens nothing now
        self.assertEqual(old.ask("GET", mine)[0], 404)
        self.assertEqual(old.ask("POST", mine + "follow", {"frontier": "zone:praxanto.example"})[0], 401)

        self.sign_in_as(alice, "alice-example")
        self.assertIn(iid, self.me(alice))
        self.assertEqual(alice.ask("GET", mine)[0], 200)
        status, _, body = alice.ask("POST", mine + "follow", {"frontier": "zone:praxanto.example"})
        self.assertEqual(status, 200, body)

        bob = self.browser()
        self.sign_in_as(bob, "bob-example")
        bob_id = self.github.id_of("bob-example")
        for path in ("", "index.html", "blast.json", "map.json", "frontier.json"):
            self.assertEqual(bob.ask("GET", mine + path)[0], 404, path)
        self.assertEqual(bob.ask("GET", mine.rstrip("/"))[0], 404)
        self.assertEqual(bob.ask("POST", mine + "follow", {"frontier": "zone:praxanto.example"})[0], 404)
        self.assertEqual(bob.ask("POST", mine + "delete", {})[0], 404)
        self.assertNotIn(iid, self.me(bob))
        theirs = self.start_demo(bob)
        self.assertEqual(alice.ask("GET", theirs)[0], 404)
        self.assertTrue((self.data / iid).is_dir())  # bob's tries changed nothing of alice's

        alice_too = self.browser()  # alice, signed in from a second browser
        self.sign_in_as(alice_too, "alice-example")
        status, _, body = alice.ask("POST", "/me/delete", {})
        self.assertEqual(status, 400)  # the box was not ticked
        self.assertTrue((self.data / iid).is_dir())
        status, _, body = alice.ask("POST", "/me/delete", {"confirm": "yes"})
        self.assertEqual(status, 200, body)
        self.assertIn("Deleted: 1 investigation", body.decode("utf-8"))
        self.assertFalse((self.data / iid).exists())
        self.assertIsNone(self.sign_in.user(alice_id))
        self.assertNotIn(users.SESSION_COOKIE, alice.jar)
        for b in (alice, alice_too):
            self.assertNotIn("Signed in as", self.me(b))
            self.assertEqual(b.ask("POST", "/i", {"demo": "praxanto"})[0], 401)
        self.assertEqual(bob.ask("GET", theirs)[0], 200)  # bob's investigation, row and session stay
        self.assertIsNotNone(self.sign_in.user(bob_id))
        self.assertIn("Signed in as <b>bob-example</b>", self.me(bob))

        self.nothing_kept_but_what_is_said()

    def nothing_kept_but_what_is_said(self) -> None:
        """No token GitHub gave is in a file of the data folder, app.sqlite, the server's output or a cookie; the
        users table holds the id, the login and two times, and nothing else."""
        self.assertGreaterEqual(len(self.github.issued), 4)
        files = [p for p in self.data.rglob("*") if p.is_file()]
        self.assertIn(self.data / "app.sqlite", files)
        output = self.out.getvalue()
        for secret in [*self.github.issued, CLIENT_SECRET, KEY]:
            for f in files:
                self.assertNotIn(secret.encode("utf-8"), f.read_bytes(), f)
            self.assertNotIn(secret, output)
            for b in self.browsers:
                for value in b.seen:
                    self.assertNotIn(secret, value)
        conn = sqlite3.connect(self.data / "app.sqlite")
        columns = [row[1] for row in conn.execute("PRAGMA table_info(users)")]
        tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        conn.close()
        self.assertEqual(columns, ["github_id", "login", "first_seen", "last_seen"])
        self.assertEqual(tables, ["users"])

    def test_the_request_to_github_and_the_cookies(self) -> None:
        b = self.browser()
        query = self.authorize(b)
        self.assertEqual(query["client_id"], CLIENT_ID)
        self.assertEqual(query["redirect_uri"], f"http://localhost:{self.port}/auth/github/callback")
        self.assertGreaterEqual(len(query["state"]), 32)
        self.assertNotIn("scope", query)  # no scopes are asked for
        state_cookie = b.seen[-1]
        for attr in ("Path=/auth/github", "HttpOnly", "SameSite=Lax", f"Max-Age={users.STATE_SECONDS}"):
            self.assertIn(attr, state_cookie)
        self.assertNotIn("Secure", state_cookie)  # asked over plain HTTP, on this machine
        self.assertNotEqual(self.authorize(self.browser())["state"], query["state"])  # a fresh state each time

        b.ask("GET", self.at_github(query, "carol-example"))
        session_cookie = b.seen[-1]
        self.assertTrue(session_cookie.startswith(users.SESSION_COOKIE + "="))
        for attr in ("Path=/", "HttpOnly", "SameSite=Lax"):
            self.assertIn(attr, session_cookie)
        self.assertTrue(any(c.startswith(users.STATE_COOKIE + "=;") and "Max-Age=0" in c for c in b.seen))  # the state is spent
        self.assertEqual(self.github.user_asks, [f"Bearer {self.github.issued[0]}"])

        row = self.sign_in.user(self.github.id_of("carol-example"))
        self.assertEqual(row["login"], "carol-example")
        self.assertEqual(row["first_seen"], row["last_seen"])
        self.clock.at += 2 * 3600
        self.sign_in_as(self.browser(), "carol-example")
        later = self.sign_in.user(self.github.id_of("carol-example"))
        self.assertEqual(later["first_seen"], row["first_seen"])
        self.assertGreater(later["last_seen"], row["last_seen"])

    def test_sign_in_moves_to_the_address_of_the_callback(self) -> None:
        """Asked under 127.0.0.1, sign-in first sends the browser to localhost, where the callback sets its cookies."""
        b = self.browser("127.0.0.1")
        status, headers, _ = b.ask("GET", "/auth/github")
        self.assertEqual((status, headers["Location"]), (303, f"http://localhost:{self.port}/auth/github"))
        self.assertEqual(b.jar, {})

    def test_the_state_is_checked(self) -> None:
        a = self.browser()
        query = self.authorize(a)
        back = self.at_github(query, "alice-example")

        stranger = self.browser()  # the callback, opened in a browser the sign-in did not start in
        status, _, body = stranger.ask("GET", back)
        self.assertEqual(status, 403)
        self.assertIn("could not be checked", body.decode("utf-8"))

        path, _, q = back.partition("?")
        code = parse_qs(q)["code"][0]
        status, _, _ = a.ask("GET", f"{path}?{urlencode({'code': code, 'state': 'another-state-altogether'})}")
        self.assertEqual(status, 403)
        status, _, _ = a.ask("GET", f"{path}?{urlencode({'code': code})}")  # no state at all
        self.assertEqual(status, 403)

        forger = self.browser()  # a state cookie that matches the query, but signed with no key of this server's
        forger.jar[users.STATE_COOKIE] = (f"{query['state']}.{int(self.clock())}.{'0' * 64}", "/auth/github")
        self.assertEqual(forger.ask("GET", back)[0], 403)
        other = users.SignIn(Path(self.tmp.name) / "other.sqlite", CLIENT_ID, CLIENT_SECRET, "another-key-" + "x" * 32,
                             f"http://localhost:{self.port}", clock=self.clock)
        forger.jar[users.STATE_COOKIE] = (other._signed("state", f"{query['state']}.{int(self.clock())}"), "/auth/github")
        self.assertEqual(forger.ask("GET", back)[0], 403)

        late = self.browser()  # back from GitHub after more than ten minutes
        late_back = self.at_github(self.authorize(late), "alice-example")
        self.clock.at += users.STATE_SECONDS + 1
        self.assertEqual(late.ask("GET", late_back)[0], 403)

        declined = self.browser()
        q = self.authorize(declined)
        self.assertEqual(declined.ask("GET", "/auth/github/callback?" + urlencode({"error": "access_denied", "state": q["state"]}))[0], 403)

        self.assertEqual(self.github.exchanges, 0)  # none of those asked GitHub for a token
        for b in self.browsers:
            self.assertNotIn(users.SESSION_COOKIE, b.jar)
        self.assertNotIn("Signed in as", self.me(a))

        self.clock.at -= users.STATE_SECONDS + 1
        self.sign_in_as(self.browser(), "alice-example")  # and one that starts and ends in the same browser works
        self.assertEqual(self.github.exchanges, 1)

    def test_a_code_github_refuses_signs_no_one_in(self) -> None:
        b = self.browser()
        query = self.authorize(b)
        status, _, body = b.ask("GET", "/auth/github/callback?" + urlencode({"code": "0" * 20, "state": query["state"]}))
        self.assertEqual(status, 502)
        self.assertIn("GitHub gave no token: The code passed is incorrect or expired.", body.decode("utf-8"))
        self.assertNotIn(users.SESSION_COOKIE, b.jar)
        self.assertEqual(self.github.issued, [])

    def test_a_forged_session_cookie_opens_nothing(self) -> None:
        alice = self.browser()
        self.sign_in_as(alice, "alice-example")
        mine = self.start_demo(alice)
        real = alice.jar[users.SESSION_COOKIE][0]
        sid, mac = real.rsplit(".", 1)
        other = users.SignIn(Path(self.tmp.name) / "other.sqlite", CLIENT_ID, CLIENT_SECRET, "another-key-" + "x" * 32,
                             f"http://localhost:{self.port}", clock=self.clock)
        forged = [f"{sid}.{'0' * 64}", f"{sid}.{mac[:-1]}{'0' if mac[-1] != '0' else '1'}", other._signed("session", sid),
                  sid, f"{sid}.", "", f"{'A' * 43}.{mac}", real + "x"]
        for cookie in forged:
            b = Browser(self.port)
            b.jar[users.SESSION_COOKIE] = (cookie, "/")
            self.assertNotIn("Signed in as", self.me(b), cookie)
            self.assertEqual(b.ask("GET", mine)[0], 404, cookie)
            self.assertEqual(b.ask("POST", "/i", {"demo": "praxanto"})[0], 401, cookie)
            self.assertEqual(b.ask("POST", mine + "follow", {"frontier": "zone:praxanto.example"})[0], 401, cookie)
            self.assertEqual(b.ask("POST", "/me/delete", {"confirm": "yes"})[0], 401, cookie)
        self.assertEqual(alice.ask("GET", mine)[0], 200)  # the real one still opens it

        self.clock.at += users.SESSION_SECONDS + 1  # a session ends after its hours
        self.assertEqual(alice.ask("GET", mine)[0], 404)
        self.assertNotIn("Signed in as", self.me(alice))

    def test_a_form_from_another_site_is_refused(self) -> None:
        alice = self.browser()
        self.sign_in_as(alice, "alice-example")
        mine = self.start_demo(alice)
        for path, form in (("/auth/signout", {}), ("/me/delete", {"confirm": "yes"}), ("/i", {"demo": "praxanto"})):
            self.assertEqual(alice.ask("POST", path, form, origin="https://elsewhere.example")[0], 403, path)
        self.assertEqual(alice.ask("GET", mine)[0], 200)  # still signed in, and nothing was deleted
        self.assertEqual(len(investigations.listing(self.data, f"github:{self.github.id_of('alice-example')}")), 1)

    def test_the_session_token_goes_to_github_and_nowhere_else(self) -> None:
        """token() gives the signed-in account's own token to a request to GitHub; owner() names the account."""
        alice = self.browser()
        self.sign_in_as(alice, "alice-example")
        given = []

        def start_lead(data, owner, kind, value, token=None, limit=None):
            given.append((owner, kind, value, token))
            return {"id": "0123456789ab", "title": f"github.com/{value}"}

        with mock.patch.object(serve.investigations, "start_lead", side_effect=start_lead):
            status, headers, _ = alice.ask("POST", "/i", {"kind": "github", "value": "sample-owner"})
            self.assertEqual((status, headers["Location"]), (303, "/i/0123456789ab/"))
            self.assertEqual(self.browser().ask("POST", "/i", {"kind": "github", "value": "sample-owner"})[0], 401)
        self.assertEqual(given, [(f"github:{self.github.id_of('alice-example')}", "github", "sample-owner", self.github.issued[0])])

    def test_the_privacy_page(self) -> None:
        b = self.browser()
        status, _, body = b.ask("GET", "/privacy")
        self.assertEqual(status, 200)
        page = body.decode("utf-8")
        for words in ("numeric id", "No email address", "never written to disk, a log or a cookie", "Until you delete it",
                      "signed out", "Sign in with GitHub"):
            self.assertIn(words, page)
        self.assertNotIn('action="/me/delete"', page)  # nothing to delete until one signs in
        self.sign_in_as(b, "alice-example")
        page = b.ask("GET", "/privacy")[2].decode("utf-8")
        self.assertIn('action="/me/delete"', page)
        self.assertIn("Signed in as <b>alice-example</b>", page)


class SignInOverHTTPS(SignInCase):
    """Behind Fly's proxy, which ends TLS and says so in X-Forwarded-Proto: the cookies are Secure."""

    url_scheme = "https"

    def test_the_cookies_are_secure(self) -> None:
        b = self.browser()
        https = {"X-Forwarded-Proto": "https"}
        status, headers, _ = b.ask("GET", "/auth/github")  # asked over plain HTTP: sent to the HTTPS address first
        self.assertEqual((status, headers["Location"]), (303, f"https://localhost:{self.port}/auth/github"))
        self.sign_in_as(b, "alice-example", headers=https)
        self.assertEqual(len(b.seen), 3)  # the state, the state spent, the session
        for value in b.seen:
            self.assertIn("Secure", value)
            self.assertIn("HttpOnly", value)
        self.assertIn("Signed in as", b.ask("GET", "/me", headers=https)[2].decode("utf-8"))


class ThroughMain(SignInCase):
    """serve.py started as it is started by hand, in a process of its own: the three variables, --github and
    --github-api point sign-in at the stand-in. A restart signs everyone out, and the investigations stay."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"
        self.github = StandIn(CLIENT_ID, CLIENT_SECRET).start()
        self.port = free_port()
        self.out = io.StringIO()
        self.browsers = []
        self.printed = Path(self.tmp.name) / "printed.txt"  # what the server prints, outside the data folder
        self.proc = None
        self.start()

    def tearDown(self) -> None:
        self.stop()
        self.github.stop()
        self.tmp.cleanup()

    def start(self) -> None:
        env = {k: v for k, v in os.environ.items() if k not in (*users.NEEDED, "PUBLIC_URL", "GITHUB_TOKEN")}
        env.update(GITHUB_CLIENT_ID=CLIENT_ID, GITHUB_CLIENT_SECRET=CLIENT_SECRET, SESSION_KEY=KEY, PYTHONUNBUFFERED="1")
        with open(self.printed, "a") as out:
            self.proc = subprocess.Popen([sys.executable, str(Path(serve.__file__)), "--store", str(self.data / "no-store.rl"),
                                          "--data", str(self.data), "--port", str(self.port),
                                          "--github", self.github.url, "--github-api", self.github.url],
                                         env=env, stdout=out, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 60
        while True:
            self.assertIsNone(self.proc.poll(), self.printed.read_text())
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=0.5).close()
                return
            except OSError:
                self.assertLess(time.monotonic(), deadline, "serve.py did not start listening")
                time.sleep(0.2)

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(timeout=20)

    def test_sign_in_through_main_and_a_restart_signs_everyone_out(self) -> None:
        dana = self.browser()
        self.sign_in_as(dana, "dana-example")
        self.assertIn("Signed in as <b>dana-example</b>", self.me(dana))
        mine = self.start_demo(dana)
        self.assertEqual(dana.ask("GET", mine)[0], 200)

        self.stop()
        self.start()
        self.assertNotIn("Signed in as", self.me(dana))  # the cookie names a session the new process never had
        self.assertEqual(dana.ask("GET", mine)[0], 404)
        self.sign_in_as(dana, "dana-example")
        self.assertEqual(dana.ask("GET", mine)[0], 200)  # the investigation stayed
        self.stop()

        printed = self.printed.read_text()
        self.assertIn(f"sign-in        with GitHub at {self.github.url}, callback http://localhost:{self.port}/auth/github/callback", printed)
        self.assertEqual(len(self.github.issued), 2)
        files = [p for p in self.data.rglob("*") if p.is_file()]
        self.assertIn(self.data / "app.sqlite", files)
        for secret in [*self.github.issued, CLIENT_SECRET, KEY]:
            self.assertNotIn(secret, printed)
            for f in files:
                self.assertNotIn(secret.encode("utf-8"), f.read_bytes(), f)


class WithoutSignIn(unittest.TestCase):
    """On 127.0.0.1 with sign-in not set up: one person, "local", and GITHUB_TOKEN from the shell, as before."""

    def test_one_person_and_the_shells_token(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            port = free_port()
            server = ThreadingHTTPServer(("127.0.0.1", port), serve.handler(Path(tmp) / "no-store.rl", port, data=Path(tmp)))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            given = []

            def start_lead(data, owner, kind, value, token=None, limit=None):
                given.append((owner, token))
                return {"id": "0123456789ab", "title": value}

            try:
                b = Browser(port, "127.0.0.1")
                with mock.patch.object(serve.investigations, "start_lead", side_effect=start_lead), \
                        mock.patch.dict(os.environ, {"GITHUB_TOKEN": "shell-token-for-the-test"}):
                    self.assertEqual(b.ask("POST", "/i", {"kind": "github", "value": "sample-owner"})[0], 303)
                self.assertEqual(given, [("local", "shell-token-for-the-test")])
                for path in ("/auth/github", "/auth/github/callback", "/privacy"):
                    self.assertEqual(b.ask("GET", path)[0], 404, path)
                for path in ("/auth/signout", "/me/delete"):
                    self.assertEqual(b.ask("POST", path, {})[0], 404, path)
                page = b.ask("GET", "/me")[2].decode("utf-8")
                self.assertNotIn("Sign in", page)
                self.assertEqual(list(Path(tmp).iterdir()), [])  # no app.sqlite
            finally:
                server.shutdown()
                server.server_close()


class Configure(unittest.TestCase):
    """When serve.py accepts --data, and with what."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"
        self.all = {"GITHUB_CLIENT_ID": CLIENT_ID, "GITHUB_CLIENT_SECRET": CLIENT_SECRET, "SESSION_KEY": KEY}

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_the_rules(self) -> None:
        self.assertIsNone(users.configure({}, False, self.data, 8765))  # this machine, one person
        self.assertIsNone(users.configure({}, True, None, 8080))       # public, the committed store only
        with self.assertRaisesRegex(users.Unconfigured, "needs sign-in with GitHub"):
            users.configure({}, True, self.data, 8080)
        with self.assertRaisesRegex(users.Unconfigured, "SESSION_KEY is not set"):
            users.configure({**self.all, "SESSION_KEY": ""}, False, self.data, 8765)
        with self.assertRaisesRegex(users.Unconfigured, "GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET are not set"):
            users.configure({"SESSION_KEY": KEY}, True, self.data, 8080)
        with self.assertRaisesRegex(users.Unconfigured, "at least 32 characters"):
            users.configure({**self.all, "SESSION_KEY": "short"}, False, self.data, 8765)
        with self.assertRaisesRegex(users.Unconfigured, "needs --url"):
            users.configure(self.all, True, self.data, 8080)
        with self.assertRaisesRegex(users.Unconfigured, "must start with https://"):
            users.configure(self.all, True, self.data, 8080, url="http://stack.beverage.me")
        with self.assertRaisesRegex(users.Unconfigured, "no path"):
            users.configure(self.all, True, self.data, 8080, url="https://stack.beverage.me/me")
        local = users.configure(self.all, False, self.data, 8765)
        self.assertEqual((local.callback, local.web, local.api),
                         ("http://localhost:8765/auth/github/callback", "https://github.com", "https://api.github.com"))
        hosted = users.configure(self.all, True, self.data, 8080, url="https://stack.beverage.me")
        self.assertEqual(hosted.callback, "https://stack.beverage.me/auth/github/callback")
        self.assertEqual(hosted.db, self.data / "app.sqlite")

    def test_serve_refuses_data_on_a_public_address_without_sign_in(self) -> None:
        """serve.py stops before it listens: nothing is bound."""
        env = {k: v for k, v in os.environ.items() if k not in users.NEEDED and k != "PUBLIC_URL"}
        run = subprocess.run([sys.executable, str(Path(serve.__file__)), "--host", "0.0.0.0", "--port", str(free_port()),
                              "--data", str(self.data)], env=env, capture_output=True, text=True, timeout=60)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("needs sign-in with GitHub", run.stderr)
        self.assertFalse(self.data.exists())
        run = subprocess.run([sys.executable, str(Path(serve.__file__)), "--host", "0.0.0.0", "--port", str(free_port()),
                              "--data", str(self.data)], env={**env, **self.all}, capture_output=True, text=True, timeout=60)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("needs --url", run.stderr)


if __name__ == "__main__":
    unittest.main()
