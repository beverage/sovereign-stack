"""Simulated providers: a GitHub and a Cloudflare that answer at the wire, for a constructed example.

Each fake answers the endpoints the readers ask for, in the provider's own shapes, from one scenario file
(fixtures/sim/<name>/scenario.json). The readers, github.py, account/cloudflare.py and account/aws.py, reach a fake over HTTP
the way they reach the real provider: only their base address and their token change. So the code that would
read a real account is the code that runs.

    GitHub      /sim/github/user, /users/{owner}/repos, /repos/{owner}/{repo}, /repos/{owner}/{repo}/tarball
    Cloudflare  /sim/cloudflare/client/v4/user/tokens/verify, /accounts, /zones, /zones/{id}/dns_records,
                /accounts/{id}/pages/projects
    AWS         /sim/aws/<the endpoint's host>/...: STS GetCallerIdentity, Resource Explorer Search, and Bedrock
                ListInferenceProfiles, each request's Signature Version 4 checked against the scenario's secret

No such company, account, zone or repository exists. Every response carries the header X-Simulated with the
scenario's label, and every read made through a fake records it as simulated. The tokens are part of the
scenario, written in it: they open nothing anywhere else.

serve.py mounts `answer` under /sim/ and says where with `serve_at`. Anything else (a test, the command line)
gets a server of its own on 127.0.0.1 from `base()`, started on first use. GET is answered, and POST for AWS.

Standard library only.
"""
from __future__ import annotations

import datetime
import gzip
import hashlib
import hmac
import io
import json
import re
import tarfile
import threading
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from account import aws as aws_reader

ROOT = Path(__file__).resolve().parent.parent
SCENARIOS = ROOT / "fixtures" / "sim"
PREFIX = "/sim"
EPOCH = 1_765_324_800  # 10 December 2025, 00:00 UTC: the time every file in a tarball carries, so an archive is the same each time


def names() -> list[str]:
    return sorted(p.parent.name for p in SCENARIOS.glob("*/scenario.json"))


@lru_cache(maxsize=None)
def scenario(name: str) -> dict:
    if name not in names():
        raise KeyError(f"no simulated scenario named {name!r}")
    return json.loads((SCENARIOS / name / "scenario.json").read_text(encoding="utf-8"))


def _hex(*parts: str) -> str:
    """A stable 32-character id, as Cloudflare's are, from what it names."""
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()[:32]


# ---- where the fakes answer

_at: list[str] = []
_lock = threading.Lock()


def serve_at(address: str) -> None:
    """serve.py says where it answers under /sim/, such as http://127.0.0.1:8765/sim."""
    with _lock:
        _at[:] = [address.rstrip("/")]


def base() -> str:
    """Where the fakes answer: serve.py's address, or a server of this module's own on 127.0.0.1, started now."""
    with _lock:
        if not _at:
            server = ThreadingHTTPServer(("127.0.0.1", 0), _Alone)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            _at.append(f"http://127.0.0.1:{server.server_address[1]}{PREFIX}")
        return _at[0]


def github(name: str) -> tuple[str, str]:
    """The simulated GitHub's API address and the scenario's token."""
    return f"{base()}/{name}/github", scenario(name)["github"]["token"]


def cloudflare(name: str) -> tuple[str, str]:
    """The simulated Cloudflare's API address (as https://api.cloudflare.com/client/v4) and the scenario's token."""
    return f"{base()}/{name}/cloudflare/client/v4", scenario(name)["cloudflare"]["token"]


def aws(name: str) -> tuple[str, dict]:
    """The simulated AWS's address (each endpoint's host is the first part of the path under it) and the scenario's credentials."""
    a = scenario(name)["aws"]
    return f"{base()}/{name}/aws", {"key_id": a["key_id"], "secret": a["secret"]}


class _Alone(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        self._reply(*answer(self.path, dict(self.headers), "POST", self.rfile.read(min(length, BODY))))

    def do_GET(self) -> None:
        self._reply(*answer(self.path, dict(self.headers)))

    def _reply(self, status: int, kind: str, body: bytes, headers: dict) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args) -> None:
        pass


# ---- answering

BODY = 64 * 1024  # the most a request to a fake may send


def answer(path: str, headers: dict, method: str = "GET", body: bytes = b"") -> tuple[int, str, bytes, dict]:
    """The answer to `method` `path` (from /sim/ on): status, content type, body, and headers. Never raises for a bad request."""
    url = urlsplit(path)
    m = re.match(rf"^{PREFIX}/([a-z0-9-]+)/(github|cloudflare/client/v4|aws)(/.*)?$", url.path)
    if not m or m[1] not in names():
        return _json(404, {"message": "Not Found: no simulated provider here (try /sim/praxanto/github/user)"}, "")
    name, provider, rest = m[1], m[2], m[3] or "/"
    auth = next((v for k, v in headers.items() if k.lower() == "authorization"), None)
    query = {k: v[-1] for k, v in parse_qs(url.query).items()}
    if provider == "aws":
        return _aws(name, method, path, {k.lower(): v for k, v in headers.items()}, body)
    if method != "GET":
        return _json(405, {"message": "only GET is answered here"}, scenario(name)["label"])
    if provider == "github":
        return _github(name, rest, auth, query)
    return _cloudflare(scenario(name), rest, auth, query)


def _json(status: int, body, label: str, **more: str) -> tuple[int, str, bytes, dict]:
    return status, "application/json; charset=utf-8", json.dumps(body, indent=1).encode(), {"X-Simulated": label, **more}


# ---- GitHub

def _github(name: str, path: str, auth: str | None, query: dict) -> tuple[int, str, bytes, dict]:
    s = scenario(name)
    g, label = s["github"], s["label"]
    token = (auth or "").removeprefix("Bearer ").removeprefix("token ").strip()
    if auth and token != g["token"]:
        return _json(401, {"message": "Bad credentials", "documentation_url": "https://docs.github.com/rest"}, label)
    if path == "/user":
        if not auth:
            return _json(401, {"message": "Requires authentication", "documentation_url": "https://docs.github.com/rest"}, label)
        return _json(200, {"login": g["login"], "id": int(_hex("github", g["login"])[:7], 16), "type": "User", "name": g["name"],
                           "bio": label, "public_repos": len(g["repos"])}, label, **{"X-OAuth-Scopes": "public_repo, read:org"})
    if m := re.fullmatch(r"/(?:users|orgs)/([^/]+)/repos", path):
        if m[1].lower() != g["login"]:
            return _json(404, {"message": "Not Found"}, label)
        repos = sorted((_repo(name, r) for r in g["repos"]), key=lambda r: r["pushed_at"], reverse=True)
        per, page = _int(query.get("per_page"), 30), _int(query.get("page"), 1)
        return _json(200, repos[(page - 1) * per: page * per], label)
    if m := re.fullmatch(r"/repos/([^/]+)/([^/]+)(/tarball(?:/[^/]+)?)?", path):
        if m[1].lower() != g["login"] or m[2] not in g["repos"]:
            return _json(404, {"message": "Not Found"}, label)
        if not m[3]:
            return _json(200, _repo(name, m[2]), label)
        body, _ = _tarball(name, m[2])
        return 200, "application/x-gzip", body, {"X-Simulated": label, "Content-Disposition": f"attachment; filename={g['login']}-{m[2]}.tar.gz"}
    return _json(404, {"message": "Not Found", "documentation_url": "https://docs.github.com/rest"}, label)


def _repo(scn: str, name: str) -> dict:
    g = scenario(scn)["github"]
    files = _files(scn, name)
    return {"id": int(_hex("repo", name)[:7], 16), "name": name, "full_name": f"{g['login']}/{name}", "private": False,
            "visibility": "public", "fork": False, "archived": False, "owner": {"login": g["login"], "type": "User"},
            "description": g["repos"][name]["description"], "default_branch": "main", "pushed_at": g["repos"][name]["pushed"],
            "size": max(1, -(-sum(len(b) for _, b in files) // 1024))}


@lru_cache(maxsize=None)
def _files(name: str, repo: str) -> tuple[tuple[str, bytes], ...]:
    folder = ROOT / scenario(name)["github"]["repositories"] / repo
    out = []
    for p in sorted(folder.rglob("*")):
        rel = p.relative_to(folder)
        if p.is_file() and not p.is_symlink() and ".git" not in rel.parts and p.name != ".DS_Store":
            out.append((rel.as_posix(), p.read_bytes()))
    return tuple(out)


@lru_cache(maxsize=None)
def _tarball(name: str, repo: str) -> tuple[bytes, str]:
    """A gzipped tarball as GitHub makes one: a top folder <owner>-<repo>-<short commit>, and the commit in a pax header."""
    files = _files(name, repo)
    commit = hashlib.sha1(b"".join(rel.encode() + b"\0" + data + b"\0" for rel, data in files)).hexdigest()
    top = f"{scenario(name)['github']['login']}-{repo}-{commit[:7]}"
    raw = io.BytesIO()
    with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT, pax_headers={"comment": commit}) as tar:
            folders = {top} | {f"{top}/{p}" for rel, _ in files for p in _parents(rel)}
            for d in sorted(folders):
                info = tarfile.TarInfo(d + "/")
                info.type, info.mode, info.mtime = tarfile.DIRTYPE, 0o755, EPOCH
                tar.addfile(info)
            for rel, data in files:
                info = tarfile.TarInfo(f"{top}/{rel}")
                info.size, info.mode, info.mtime = len(data), 0o644, EPOCH
                tar.addfile(info, io.BytesIO(data))
    return raw.getvalue(), commit


def _int(value: str | None, default: int) -> int:
    """A page number or size from the query: a positive whole number, else the default."""
    return int(value) if value and value.isdigit() and int(value) > 0 else default


def _parents(rel: str) -> list[str]:
    parts = rel.split("/")[:-1]
    return ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]


# ---- Cloudflare

def _cloudflare(s: dict, path: str, auth: str | None, query: dict) -> tuple[int, str, bytes, dict]:
    c, label = s["cloudflare"], s["label"]
    account = _hex("account", s["title"])
    if (auth or "").removeprefix("Bearer ").strip() != c["token"]:
        return _cf(401, None, label, errors=[{"code": 10000, "message": "Authentication error"}])
    if path == "/user/tokens/verify":
        return _cf(200, {"id": _hex("token", c["token"]), "status": "active"}, label,
                   messages=[{"code": 10000, "message": "This API Token is valid and active", "type": None}])
    if path == "/accounts":
        return _page([{"id": account, "name": c["account"], "type": "standard"}], query, label)
    if path == "/zones":
        zones = [{"id": _hex("zone", z["name"]), "name": z["name"], "status": z["status"], "paused": False, "type": "full",
                  "plan": {"name": z["plan"]}, "account": {"id": account, "name": c["account"]},
                  "name_servers": ["ada.ns.cloudflare.com", "bob.ns.cloudflare.com"]} for z in c["zones"]]
        if query.get("name"):
            zones = [z for z in zones if z["name"] == query["name"]]
        return _page(zones, query, label)
    if m := re.fullmatch(r"/zones/([0-9a-f]{32})/dns_records", path):
        zone = next((z for z in c["zones"] if _hex("zone", z["name"]) == m[1]), None)
        if zone is None:
            return _cf(404, None, label, errors=[{"code": 7003, "message": "Could not route to /zones/" + m[1] + "/dns_records, perhaps your object identifier is invalid?"}])
        records = [{"id": _hex("record", zone["name"], r["type"], r["name"], r["content"]), "zone_id": m[1], "zone_name": zone["name"],
                    "name": r["name"], "type": r["type"], "content": r["content"], "proxiable": r["type"] in ("A", "AAAA", "CNAME"),
                    "proxied": bool(r.get("proxied")), "ttl": 1 if r.get("proxied") else 3600,
                    **({"priority": r["priority"]} if "priority" in r else {}), **({"data": r["data"]} if "data" in r else {}),
                    "comment": None, "tags": []} for r in zone["records"]]
        return _page(records, query, label)
    if path == f"/accounts/{account}/pages/projects":
        return _page(c["pages"], query, label)
    return _cf(404, None, label, errors=[{"code": 7003, "message": f"Could not route to {path}, perhaps your object identifier is invalid?"}])


def _cf(status: int, result, label: str, errors=None, messages=None, info=None) -> tuple[int, str, bytes, dict]:
    body = {"success": status < 400, "errors": errors or [], "messages": messages or [], "result": result}
    if info:
        body["result_info"] = info
    return _json(status, body, label)


def _page(items: list, query: dict, label: str) -> tuple[int, str, bytes, dict]:
    per, page = min(_int(query.get("per_page"), 20), 100), _int(query.get("page"), 1)
    shown = items[(page - 1) * per: page * per]
    return _cf(200, shown, label, info={"page": page, "per_page": per, "count": len(shown), "total_count": len(items),
                                        "total_pages": max(1, -(-len(items) // per))})


# ---- AWS

def _aws(name: str, method: str, path: str, headers: dict, body: bytes) -> tuple[int, str, bytes, dict]:
    """STS, Resource Explorer and Bedrock, each at its own host, as the path's first part names it. Every request must be
    signed with the scenario's key (Signature Version 4, checked here as AWS checks it, within 15 minutes of its date)."""
    s = scenario(name)
    a, label = s["aws"], s["label"]
    url = urlsplit(path)
    m = re.match(rf"^{PREFIX}/{name}/aws/([a-z0-9.-]+\.amazonaws\.com)(/[^?]*)?$", url.path)
    if not m:
        return _aws_error(404, "UnknownEndpoint", "no simulated AWS endpoint here", label, xml=False)
    host, rest = m[1], m[2] or "/"
    service, region = ("sts", "us-east-1") if host == "sts.amazonaws.com" else (host.split(".")[0], host.split(".")[1])
    xml = service == "sts"
    if why := _unsigned(method, path, headers, body, a, service, region):
        return _aws_error(403, "SignatureDoesNotMatch" if "signature" in why else "InvalidClientTokenId", why, label, xml)
    if service == "sts" and method == "POST" and parse_qs(body.decode("utf-8", "replace")).get("Action") == ["GetCallerIdentity"]:
        rid = _hex("request", path, headers.get("x-amz-date", ""))
        text = (f'<GetCallerIdentityResponse xmlns="https://sts.amazonaws.com/doc/2011-06-15/">\n  <GetCallerIdentityResult>\n'
                f'    <Arn>{a["identity"]}</Arn>\n    <UserId>AROASIMULATED:sovereign-stack</UserId>\n    <Account>{a["account"]}</Account>\n'
                f'  </GetCallerIdentityResult>\n  <ResponseMetadata>\n    <RequestId>{rid[:8]}-{rid[8:12]}-{rid[12:16]}-{rid[16:20]}-{rid[20:32]}</RequestId>\n'
                f'  </ResponseMetadata>\n</GetCallerIdentityResponse>\n')
        return 200, "text/xml", text.encode(), {"X-Simulated": label}
    if service == "resource-explorer-2" and method == "POST" and rest == "/Search":
        if region != a["explorer"]:
            return _aws_error(401, "UnauthorizedException", f"no aggregator index or default view in {region}", label, xml=False)
        found = [{"Arn": r["arn"], "LastReportedAt": r["reported"], "OwningAccountId": a["account"], "Properties": [],
                  "Region": r["region"], "ResourceType": r["type"], "Service": r["service"]} for r in a["resources"]]
        return _json(200, {"Count": {"Complete": True, "TotalResources": len(found)}, "Resources": found,
                           "ViewArn": f"arn:aws:resource-explorer-2:{region}:{a['account']}:view/all-resources/{_hex('view', name)[:8]}"}, label)
    if service == "bedrock" and method == "GET" and rest == "/inference-profiles":
        kind = parse_qs(url.query).get("type", [None])[-1]
        listed = [{"inferenceProfileName": p["name"], "description": p["description"], "createdAt": "2026-10-02T09:14:07Z",
                   "updatedAt": "2026-10-02T09:14:07Z", "inferenceProfileId": p["id"], "status": "ACTIVE", "type": p["type"],
                   "inferenceProfileArn": f"arn:aws:bedrock:{region}:{a['account']}:"
                                          f"{'application-inference-profile' if p['type'] == 'APPLICATION' else 'inference-profile'}/{p['id']}",
                   "models": [{"modelArn": f"arn:aws:bedrock:{d}::foundation-model/{p['model']}"} for d in p["destinations"]]}
                  for p in a["profiles"] if p["region"] == region and (kind is None or p["type"] == kind)]
        return _json(200, {"inferenceProfileSummaries": listed}, label)
    return _aws_error(404, "UnknownOperation", f"the simulated AWS does not answer {method} {rest} at {host}", label, xml)


def _unsigned(method: str, path: str, headers: dict, body: bytes, a: dict, service: str, region: str) -> str | None:
    """Why a request is not signed with the scenario's key for this service and region, or None when it is."""
    m = re.fullmatch(r"AWS4-HMAC-SHA256 Credential=([^/]+)/(\d{8})/([a-z0-9-]+)/([a-z0-9-]+)/aws4_request, "
                     r"SignedHeaders=([a-z0-9;-]+), Signature=([0-9a-f]{64})", headers.get("authorization", ""))
    if not m:
        return "the request is not signed with Signature Version 4"
    if m[1] != a["key_id"]:
        return "the security token included in the request is invalid"
    if (m[3], m[4]) != (region, service):
        return f"the signature is scoped to {m[4]} in {m[3]}, not {service} in {region}"
    try:
        when = datetime.datetime.strptime(headers.get("x-amz-date", ""), "%Y%m%dT%H%M%SZ").replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return "the request has no valid X-Amz-Date, so its signature cannot be checked"
    if abs((datetime.datetime.now(datetime.timezone.utc) - when).total_seconds()) > 900:
        return "the signature has expired: its date is more than 15 minutes from now"
    names = m[5].split(";")
    if "host" not in names or "x-amz-date" not in names:
        return "the signature does not cover Host and X-Amz-Date"
    more = {k: headers.get(k, "") for k in names if k not in ("host", "x-amz-date", "x-amz-security-token")}
    again = aws_reader.sign(method, f"http://{headers.get('host', '')}{path}", region, service, a["key_id"], a["secret"], body, more,
                            now=when, token=headers.get("x-amz-security-token"))["Authorization"]
    if not hmac.compare_digest(again.rsplit("Signature=", 1)[-1], m[6]):
        return "the request signature we calculated does not match the signature you provided"
    return None


def _aws_error(status: int, code: str, message: str, label: str, xml: bool) -> tuple[int, str, bytes, dict]:
    if xml:
        text = (f'<ErrorResponse xmlns="https://sts.amazonaws.com/doc/2011-06-15/">\n  <Error>\n    <Type>Sender</Type>\n'
                f'    <Code>{code}</Code>\n    <Message>{message}</Message>\n  </Error>\n</ErrorResponse>\n')
        return status, "text/xml", text.encode(), {"X-Simulated": label}
    return _json(status, {"__type": code, "message": message}, label, **{"x-amzn-ErrorType": code})
