"""A stand-in for GitHub's OAuth web flow, on 127.0.0.1: for the tests, and for trying sign-in with no OAuth App.

    uv run python -m tests.github_standin                # listens on 127.0.0.1:9876

then, in another shell:

    GITHUB_CLIENT_ID=standin-client GITHUB_CLIENT_SECRET=standin-secret \\
    SESSION_KEY=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))') \\
    uv run python serve.py --data --github http://127.0.0.1:9876 --github-api http://127.0.0.1:9876

and open http://localhost:8765/me. It answers the three requests sign-in makes, as GitHub does:

    GET  /login/oauth/authorize      a form asking which login to sign in as (a test passes `as=<login>` instead),
                                     then back to redirect_uri with a code and the state
    POST /login/oauth/access_token   a code for a token, once; a wrong client, secret, code or redirect_uri gets
                                     GitHub's answer, {"error": "bad_verification_code", ...}
    GET  /user                       the numeric id and login of the account a token belongs to

Every login, id, code and token is made up here, and kept in memory. Nothing is asked of github.com.
Standard library only.
"""
from __future__ import annotations

import argparse
import html
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

LOGIN_OK = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-")


class StandIn:
    """GitHub's sign-in, made up: one OAuth App (client id and secret), and accounts made on first use."""

    def __init__(self, client_id: str, client_secret: str, port: int = 0) -> None:
        self.client_id, self.client_secret = client_id, client_secret
        self.ids: dict[str, int] = {}                       # login -> numeric id
        self.codes: dict[str, tuple[str, str]] = {}         # code -> (login, redirect_uri), until exchanged
        self.tokens: dict[str, str] = {}                    # token -> login
        self.issued: list[str] = []                         # every token given out, in order
        self.authorize_asks: list[dict[str, list[str]]] = []  # the query of every GET /login/oauth/authorize
        self.exchanges = 0                                  # how many times a code was offered for a token
        self.user_asks: list[str | None] = []               # the Authorization header of every GET /user
        self.lock = threading.Lock()
        self.server = ThreadingHTTPServer(("127.0.0.1", port), self._handler())
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def start(self) -> "StandIn":
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def id_of(self, login: str) -> int:
        with self.lock:
            return self.ids.setdefault(login, 1001 + len(self.ids))

    def code_for(self, login: str, redirect_uri: str) -> str:
        code = secrets.token_hex(10)
        with self.lock:
            self.codes[code] = (login, redirect_uri)
        self.id_of(login)
        return code

    def _handler(self):
        standin = self

        class Handler(BaseHTTPRequestHandler):
            def send(self, status: int, kind: str, body: bytes, **headers: str) -> None:
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                for name, value in headers.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                url = urlsplit(self.path)
                if url.path == "/login/oauth/authorize":
                    self.authorize(parse_qs(url.query))
                elif url.path == "/user":
                    self.user()
                else:
                    self.send(404, "application/json", b'{"message": "Not Found"}')

            def do_POST(self) -> None:
                if urlsplit(self.path).path != "/login/oauth/access_token":
                    self.send(404, "application/json", b'{"message": "Not Found"}')
                    return
                length = int(self.headers.get("Content-Length") or 0)
                form = {k: v[0] for k, v in parse_qs(self.rfile.read(length).decode("utf-8")).items()}
                with standin.lock:
                    standin.exchanges += 1
                    held = standin.codes.pop(form.get("code", ""), None)
                good = (held is not None and form.get("client_id") == standin.client_id
                        and form.get("client_secret") == standin.client_secret
                        and form.get("redirect_uri", held[1]) == held[1])
                if good:
                    token = "gho_standin_" + secrets.token_hex(16)
                    with standin.lock:
                        standin.tokens[token] = held[0]
                        standin.issued.append(token)
                    answer = {"access_token": token, "token_type": "bearer", "scope": ""}
                else:
                    answer = {"error": "bad_verification_code", "error_description": "The code passed is incorrect or expired."}
                if "application/json" in self.headers.get("Accept", ""):
                    self.send(200, "application/json", json.dumps(answer).encode("utf-8"))
                else:
                    self.send(200, "application/x-www-form-urlencoded", urlencode(answer).encode("utf-8"))

            def authorize(self, asked: dict[str, list[str]]) -> None:
                standin.authorize_asks.append(asked)
                one = {k: v[0] for k, v in asked.items()}
                if one.get("client_id") != standin.client_id or not one.get("redirect_uri"):
                    self.send(404, "text/plain; charset=utf-8", b"no OAuth App with that client id here\n")
                    return
                back = one["redirect_uri"] + ("&" if "?" in one["redirect_uri"] else "?")
                state = {"state": one["state"]} if "state" in one else {}
                if one.get("cancel"):
                    self.send(302, "text/plain", b"", Location=back + urlencode({"error": "access_denied", **state}))
                    return
                login = one.get("as", "")
                if login and set(login) <= LOGIN_OK and len(login) <= 39:
                    code = standin.code_for(login, one["redirect_uri"])
                    self.send(302, "text/plain", b"", Location=back + urlencode({"code": code, **state}))
                    return
                e = html.escape
                hidden = "".join(f'<input type="hidden" name="{e(k)}" value="{e(v)}">' for k, v in one.items() if k != "as")
                page = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Stand-in for GitHub</title></head>
<body style="font: 15px/1.5 system-ui; max-width: 36em; margin: 3em auto">
<h1>Stand-in for GitHub</h1>
<p>This is not GitHub. It stands in for GitHub's sign-in, for testing. Every account here is made up.</p>
<p>{e(one['redirect_uri'])} asks to sign you in. Scopes asked: {e(one.get('scope') or 'none')}.</p>
<form method="get" action="/login/oauth/authorize">{hidden}
<label>Sign in as <input name="as" value="judge-example" required pattern="[A-Za-z0-9-]{{1,39}}"></label>
<button type="submit">Authorize</button> <button type="submit" name="cancel" value="1" formnovalidate>Cancel</button>
</form></body></html>"""
                self.send(200, "text/html; charset=utf-8", page.encode("utf-8"))

            def user(self) -> None:
                said = self.headers.get("Authorization")
                standin.user_asks.append(said)
                scheme, _, token = (said or "").partition(" ")
                login = standin.tokens.get(token) if scheme.lower() in ("bearer", "token") else None
                if login is None:
                    self.send(401, "application/json", b'{"message": "Bad credentials"}')
                    return
                self.send(200, "application/json", json.dumps({"login": login, "id": standin.id_of(login),
                                                                "type": "User"}).encode("utf-8"))

            def log_message(self, format: str, *args) -> None:  # quiet: a test reads the server's output, not this one's
                pass

        return Handler


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=9876)
    ap.add_argument("--client-id", default="standin-client")
    ap.add_argument("--client-secret", default="standin-secret")
    args = ap.parse_args()
    standin = StandIn(args.client_id, args.client_secret, args.port)
    print(f"a stand-in for GitHub at {standin.url}: client id {args.client_id}, secret {args.client_secret}", flush=True)
    try:
        standin.server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
