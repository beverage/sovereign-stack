"""Sign-in with GitHub for `serve.py --data`: the OAuth web flow, sessions, and the record of who has signed in.

The flow (GitHub's OAuth web application flow, with an OAuth App):

1. GET /auth/github sends the browser to GitHub's authorize page with the app's client id, the callback address
   and a random `state`, and asks for no scopes. The same `state` is put in a short cookie, signed, that only
   /auth/github/... receives.
2. GitHub sends the browser back to /auth/github/callback with a `code` and the `state`. The `state` must match the
   cookie's, and the cookie must be at most STATE_SECONDS old; otherwise nothing is asked of GitHub.
3. The code is exchanged for a token (POST github.com/login/oauth/access_token), and the token asks GET
   api.github.com/user for the account's numeric id and login. Nothing else is read.

What is kept, in `app.sqlite` (a table `users`): GitHub's numeric id, the login, and when the account was first and
last seen. No email address, no name, nothing else from the profile. Deleting an account deletes its row.

Sessions are held in memory only. The browser holds a random session id, signed with HMAC-SHA256 under SESSION_KEY,
in a cookie that is HttpOnly, SameSite=Lax, and Secure when the request came over HTTPS. The GitHub token stays with
the session, in memory: it is never written to disk, a log or a cookie. A restart forgets every session, so everyone
is signed out; their investigations stay.

The GitHub addresses are parameters, so a test can point them at a stand-in (tests/github_standin.py); in production
they are github.com and api.github.com. A request to GitHub follows no redirect.

Standard library only.
"""
from __future__ import annotations

import dataclasses
import datetime
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

WEB = "https://github.com"          # the authorize page and the token exchange
API = "https://api.github.com"      # GET /user
AGENT = "sovereign-stack sign-in"
NEEDED = ("GITHUB_CLIENT_ID", "GITHUB_CLIENT_SECRET", "SESSION_KEY")
KEY_LENGTH = 32                     # SESSION_KEY: at least this many characters
STATE_SECONDS = 10 * 60             # a sign-in must come back from GitHub within 10 minutes
SESSION_SECONDS = 24 * 60 * 60      # a session lasts 24 hours, or until sign-out or a restart
SEEN_EVERY = 60 * 60                # "last seen" is written at most once an hour per session
MAX_SESSIONS = 5000                 # past this, the oldest session is forgotten
WAIT = 15.0                         # seconds for each request to GitHub
STATE_COOKIE, SESSION_COOKIE = "ss_state", "ss_session"
CODE = re.compile(r"[A-Za-z0-9_-]{1,100}")
LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?")  # GitHub's rule for a login, as github.OWNER


class Refused(Exception):
    """A sign-in that could not be completed. The message is fit to show."""


class Unconfigured(Exception):
    """Sign-in is asked for, or needed, and is not set up as it must be. The message says what to set."""


@dataclasses.dataclass
class Session:
    sid: str
    github_id: int
    login: str
    token: str = dataclasses.field(repr=False)  # GitHub's token: memory only
    made: float = 0.0
    touched: float = 0.0  # when "last seen" was last written for this session

    @property
    def owner(self) -> str:
        """The owner an investigation records: from GitHub's numeric id, which stays when a login is renamed."""
        return f"github:{self.github_id}"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise Refused(f"GitHub answered {code} with a redirect; it was not followed")


def _now_iso(clock) -> str:
    return datetime.datetime.fromtimestamp(clock(), datetime.timezone.utc).isoformat(timespec="seconds")


class SignIn:
    """Everything sign-in keeps: the users table, the sessions in memory, and how to ask GitHub."""

    def __init__(self, db: Path, client_id: str, client_secret: str, key: str, url: str,
                 web: str = WEB, api: str = API, clock=time.time) -> None:
        self.db, self.client_id, self._secret = Path(db), client_id, client_secret
        self._key = key.encode("utf-8")
        site = urllib.parse.urlsplit(url)
        self.origin = f"{site.scheme}://{site.netloc}"     # where sign-in happens: the OAuth App's callback names it
        self.callback = self.origin + "/auth/github/callback"
        self.web, self.api, self.clock = web.rstrip("/"), api.rstrip("/"), clock
        self._sessions: dict[str, Session] = {}
        self._lock = threading.Lock()
        self._opener = urllib.request.build_opener(_NoRedirect())
        self.db.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS users (github_id INTEGER PRIMARY KEY, login TEXT NOT NULL, "
                         "first_seen TEXT NOT NULL, last_seen TEXT NOT NULL)")
        conn.close()

    # ---- the store

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db, timeout=10)
        conn.execute("PRAGMA secure_delete = ON")  # a deleted row is overwritten in the file, not only unlinked
        return conn

    def _seen(self, github_id: int, login: str) -> None:
        now = _now_iso(self.clock)
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    conn.execute("INSERT INTO users (github_id, login, first_seen, last_seen) VALUES (?, ?, ?, ?) "
                                 "ON CONFLICT (github_id) DO UPDATE SET login = excluded.login, last_seen = excluded.last_seen",
                                 (github_id, login, now, now))
            finally:
                conn.close()

    def user(self, github_id: int) -> dict | None:
        """The row kept for one account, or None."""
        conn = self._connect()
        try:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT * FROM users WHERE github_id = ?", (github_id,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    # ---- signing

    def _mac(self, purpose: str, value: str) -> str:
        return hmac.new(self._key, f"{purpose}:{value}".encode("utf-8"), hashlib.sha256).hexdigest()

    def _signed(self, purpose: str, value: str) -> str:
        return f"{value}.{self._mac(purpose, value)}"

    def _unsigned(self, purpose: str, cookie: str | None) -> str | None:
        """The value of a signed cookie, or None when it is missing or its signature does not match."""
        if not cookie or "." not in cookie:
            return None
        value, mac = cookie.rsplit(".", 1)
        return value if hmac.compare_digest(mac, self._mac(purpose, value)) else None

    # ---- the flow

    def begin(self) -> tuple[str, str]:
        """Where to send the browser (GitHub's authorize page), and the signed state for its cookie."""
        state = secrets.token_urlsafe(24)
        query = urllib.parse.urlencode({"client_id": self.client_id, "redirect_uri": self.callback, "state": state})
        return f"{self.web}/login/oauth/authorize?{query}", self._signed("state", f"{state}.{int(self.clock())}")

    def state_ok(self, cookie: str | None, state: str | None) -> bool:
        """The state GitHub sent back is the one this browser was given, and it is fresh."""
        held = self._unsigned("state", cookie)
        if held is None or not state or held.count(".") != 1:
            return False
        value, issued = held.split(".")
        if not issued.isdigit() or not 0 <= self.clock() - int(issued) <= STATE_SECONDS:
            return False
        return hmac.compare_digest(value.encode("utf-8"), state.encode("utf-8"))

    def _ask(self, req: urllib.request.Request, what: str) -> dict:
        try:
            with self._opener.open(req, timeout=WAIT) as resp:
                answer = json.loads(resp.read(64 * 1024))
        except urllib.error.HTTPError as err:
            raise Refused(f"GitHub answered {err.code} to {what}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as err:
            raise Refused(f"could not reach GitHub for {what} ({getattr(err, 'reason', None) or type(err).__name__})") from None
        except ValueError:
            raise Refused(f"GitHub's answer to {what} was not JSON") from None
        if not isinstance(answer, dict):
            raise Refused(f"GitHub's answer to {what} was not what it sends")
        return answer

    def finish(self, code: str) -> tuple[Session, str]:
        """Exchange the code for a token, ask who it belongs to, keep the account's row, and open a session.

        Returns the session and the signed value for its cookie. Raises Refused with words to show."""
        if not CODE.fullmatch(code or ""):
            raise Refused("GitHub sent back no code that could be used")
        body = urllib.parse.urlencode({"client_id": self.client_id, "client_secret": self._secret, "code": code,
                                       "redirect_uri": self.callback}).encode("ascii")
        answer = self._ask(urllib.request.Request(
            f"{self.web}/login/oauth/access_token", data=body, method="POST",
            headers={"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded", "User-Agent": AGENT}),
            "the exchange of the code")
        token = answer.get("access_token")
        if not isinstance(token, str) or not token:
            said = answer.get("error_description") or answer.get("error") or "no token"
            raise Refused(f"GitHub gave no token: {str(said)[:200]}")
        who = self._ask(urllib.request.Request(
            f"{self.api}/user",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                     "X-GitHub-Api-Version": "2022-11-28", "User-Agent": AGENT}),
            "the question of who signed in")
        github_id, login = who.get("id"), who.get("login")
        if not isinstance(github_id, int) or isinstance(github_id, bool) or github_id <= 0 or not isinstance(login, str) or not LOGIN.fullmatch(login):
            raise Refused("GitHub's answer did not name an account")
        self._seen(github_id, login)
        now = self.clock()
        session = Session(secrets.token_urlsafe(32), github_id, login, token, made=now, touched=now)
        with self._lock:
            self._prune(now)
            self._sessions[session.sid] = session
        return session, self._signed("session", session.sid)

    # ---- sessions

    def _prune(self, now: float) -> None:
        """Forget expired sessions, and the oldest past MAX_SESSIONS. Called with the lock held."""
        for sid in [sid for sid, s in self._sessions.items() if now - s.made > SESSION_SECONDS]:
            del self._sessions[sid]
        while len(self._sessions) >= MAX_SESSIONS:
            del self._sessions[min(self._sessions, key=lambda sid: self._sessions[sid].made)]

    def session(self, cookie: str | None) -> Session | None:
        """The session a cookie names, if its signature matches and it has not ended."""
        sid = self._unsigned("session", cookie)
        if sid is None:
            return None
        now = self.clock()
        with self._lock:
            session = self._sessions.get(sid)
            if session is None:
                return None
            if now - session.made > SESSION_SECONDS:
                del self._sessions[sid]
                return None
            stale = now - session.touched > SEEN_EVERY
            if stale:
                session.touched = now
        if stale:
            self._seen(session.github_id, session.login)
        return session

    def sign_out(self, cookie: str | None) -> None:
        sid = self._unsigned("session", cookie)
        if sid is not None:
            with self._lock:
                self._sessions.pop(sid, None)

    def forget(self, github_id: int) -> None:
        """Delete the account's row and end every session it has."""
        with self._lock:
            for sid in [sid for sid, s in self._sessions.items() if s.github_id == github_id]:
                del self._sessions[sid]
            conn = self._connect()
            try:
                with conn:
                    conn.execute("DELETE FROM users WHERE github_id = ?", (github_id,))
            finally:
                conn.close()


def cookie(name: str, value: str, path: str = "/", max_age: int | None = None, secure: bool = False) -> str:
    """A Set-Cookie value: HttpOnly and SameSite=Lax always, Secure over HTTPS. max_age 0 removes the cookie."""
    parts = [f"{name}={value}", f"Path={path}", "HttpOnly", "SameSite=Lax"]
    if max_age is not None:
        parts.append(f"Max-Age={max_age}")
    if secure:
        parts.append("Secure")
    return "; ".join(parts)


def cookies(header: str | None) -> dict[str, str]:
    """The cookies a request sent, by name. The first of a name wins, as browsers send the most specific path first."""
    out: dict[str, str] = {}
    for part in (header or "").split(";"):
        name, eq, value = part.strip().partition("=")
        if eq and name and name not in out:
            out[name] = value.strip().strip('"')
    return out


def configure(env, public: bool, data: Path | None, port: int, url: str | None = None,
              web: str = WEB, api: str = API, keyed: bool = False) -> SignIn | None:
    """Sign-in for `serve.py`, from GITHUB_CLIENT_ID, GITHUB_CLIENT_SECRET and SESSION_KEY in `env`, or None.

    None when none of the three is set: on 127.0.0.1 that is the one-person server of this machine. On a public
    address, investigations (`data`) need sign-in, so all three must be set, and `url` must name the address the OAuth
    App's callback is on, unless the whole site is behind one key (`keyed`, SITE_KEY): then everyone who has it
    shares the investigations, as on this machine. Raises Unconfigured with what to set."""
    given = {name: (env.get(name) or "").strip() for name in NEEDED}
    if not any(given.values()):
        if public and data is not None and not keyed:
            raise Unconfigured("--data on an address beyond this machine needs sign-in with GitHub: set GITHUB_CLIENT_ID, "
                               "GITHUB_CLIENT_SECRET and SESSION_KEY (docs/plans/hosted-accounts.md, B3), put the site "
                               "behind SITE_KEY, listen on 127.0.0.1, or leave --data out")
        return None
    missing = [name for name, value in given.items() if not value]
    if missing:
        raise Unconfigured(f"sign-in with GitHub needs all of {', '.join(NEEDED)}; {' and '.join(missing)} "
                           f"{'is' if len(missing) == 1 else 'are'} not set")
    if len(given["SESSION_KEY"]) < KEY_LENGTH:
        raise Unconfigured(f"SESSION_KEY must be at least {KEY_LENGTH} characters; make one with "
                           "python -c 'import secrets; print(secrets.token_urlsafe(32))'")
    if data is None:
        return None  # sign-in is for investigations: without --data there is nothing to sign in to
    if url is None:
        if public:
            raise Unconfigured("on an address beyond this machine, sign-in needs --url (or PUBLIC_URL): the address the "
                               "OAuth App's callback is on, such as https://stack.beverage.me")
        url = f"http://localhost:{port}"
    site = urllib.parse.urlsplit(url)
    if site.scheme not in ("http", "https") or not site.netloc or site.path not in ("", "/") or site.query:
        raise Unconfigured(f"--url must be an address with no path, such as https://stack.beverage.me, not {url!r}")
    if public and site.scheme != "https":
        raise Unconfigured("on an address beyond this machine, --url must start with https://")
    return SignIn(Path(data) / "app.sqlite", given["GITHUB_CLIENT_ID"], given["GITHUB_CLIENT_SECRET"], given["SESSION_KEY"],
                  url, web=web, api=api)
