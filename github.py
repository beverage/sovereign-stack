"""Public GitHub repositories as data: a check of the name, the API's size, and a tarball unpacked within limits.

Only github.com is asked: api.github.com for the API, and codeload.github.com, where the API sends a tarball. A
redirect to any other host, or away from HTTPS, is refused before anything is fetched from it. Only public
repositories are downloaded.

Downloading a repository, in order:

1. its size, from the API: over 50 MB is refused;
2. GET /repos/{owner}/{repo}/tarball, the default branch as it stands;
3. the archive is unpacked as a stream, with tarfile's data filter, into a folder of its own:
   - links (symbolic and hard), absolute paths, paths with `..`, special files and `.git` are left out;
   - a file over 1 MB is left out;
   - unpacking stops at 20,000 files or 256 MB, and says so;
   - the whole download gives up after 60 seconds, or past 256 MB downloaded, and leaves nothing behind.

Nothing in a downloaded repository is installed, built or run: the scanner reads its files as text.

A token, when one is given, is sent to api.github.com only, in a header that is not passed on through a redirect.
It is never written to a file, the journal, the store or a log, and it is never put in a message.

Every function takes `api`, the API's address. It is https://api.github.com unless a simulated GitHub (sim/) is
read instead: then that fake is asked, with the scenario's own token, and it may not redirect at all.

Standard library only.
"""
from __future__ import annotations

import datetime
import json
import re
import secrets
import shutil
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path, PurePosixPath

API = "https://api.github.com"
HOSTS = {"api.github.com", "codeload.github.com"}
AGENT = "sovereign-stack lead (public GitHub repositories, read as data)"
MAX_REPO_KB = 50 * 1024          # the API gives a repository's size in KB: over 50 MB is refused
MAX_FILE = 1024 * 1024           # a file over 1 MB is left out
MAX_FILES = 20_000               # unpacking stops at 20,000 files ...
MAX_BYTES = 256 * 1024 * 1024    # ... or 256 MB unpacked
MAX_DOWNLOAD = 256 * 1024 * 1024 # and the download itself gives up past 256 MB
SECONDS = 60                     # a download gives up after 60 seconds
LISTED = 20                      # an owner lead lists the owner's 20 most recently pushed repositories

NO_TOKEN = ("no GitHub token was given, so GitHub allows 60 API calls an hour from this address "
            "(listing an owner takes 1 call, downloading a repository 2); a token lifts that to 5,000")

# GitHub's own rules: an owner is letters, digits and single hyphens inside, at most 39 characters; a repository
# is letters, digits, '.', '_' and '-', at most 100. A repository name that starts with '.' is refused here,
# because a folder of that name is hidden from the scan.
OWNER = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?")
REPO = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]{0,99}")
NAME = re.compile(r"(?:(?:https://)?(?:www\.)?github\.com/)?(?P<owner>[^/]+)(?:/(?P<repo>[^/]+?))?(?:\.git)?/?")


class Refused(Exception):
    """A name, a repository or a download the checks did not let through. The message says why."""


# ---- the name

def parse(value: str) -> tuple[str, str | None]:
    """An owner, or an owner and a repository, from `owner`, `owner/repo`, `github.com/owner/repo` or its https:// URL."""
    m = NAME.fullmatch(value.strip())
    if not m or not OWNER.fullmatch(m["owner"]) or (m["repo"] is not None and not REPO.fullmatch(m["repo"])):
        raise Refused(f"{value!r} is not a GitHub owner or repository; give owner, owner/repo or github.com/owner/repo")
    return m["owner"], m["repo"]


def url(full: str) -> str:
    return f"https://github.com/{full}"


# ---- asking GitHub

class _OnlyGitHub(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to api.github.com or codeload.github.com, over HTTPS. The token goes to api.github.com only.

    A simulated GitHub is never followed through a redirect: it has no reason to send one.
    """

    def __init__(self, token: str | None, api: str = API):
        super().__init__()
        self._token, self._api = token, api

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parts = urllib.parse.urlsplit(newurl)
        if self._api != API:
            raise Refused(f"the simulated GitHub redirected to {parts.scheme}://{parts.hostname}; nothing was fetched from it")
        if parts.scheme != "https" or parts.hostname not in HOSTS:
            raise Refused(f"GitHub redirected to {parts.scheme}://{parts.hostname}, which is not github.com; nothing was fetched from it")
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and self._token and parts.hostname == "api.github.com":
            new.add_unredirected_header("Authorization", f"Bearer {self._token}")
        return new


def _opener(token: str | None, api: str = API):
    return urllib.request.build_opener(_OnlyGitHub(token, api))


def _left(deadline: float) -> float:
    left = deadline - time.monotonic()
    if left <= 0:
        raise Refused(f"gave up after {SECONDS} seconds; nothing was kept")
    return left


def _open(path: str, token: str | None, deadline: float, what: str, api: str = API):
    """A response from api.github.com (or `api`), following redirects within github.com only. `what` names the request in a refusal."""
    req = urllib.request.Request(f"{api}{path}", headers={"User-Agent": AGENT, "Accept": "application/vnd.github+json",
                                                          "X-GitHub-Api-Version": "2022-11-28"})
    if token:
        req.add_unredirected_header("Authorization", f"Bearer {token}")
    try:
        return _opener(token, api).open(req, timeout=min(_left(deadline), 30))
    except urllib.error.HTTPError as err:
        raise _refusal(err, what, token) from None
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        raise Refused(f"could not reach GitHub ({getattr(err, 'reason', None) or type(err).__name__})") from None


def _refusal(err: urllib.error.HTTPError, what: str, token: str | None) -> Refused:
    left = err.headers.get("X-RateLimit-Remaining") if err.headers else None
    if err.code in (403, 429) and left == "0":
        reset = err.headers.get("X-RateLimit-Reset")
        when = datetime.datetime.fromtimestamp(int(reset), datetime.timezone.utc).strftime("%H:%M UTC") if reset and reset.isdigit() else "within the hour"
        return Refused(f"GitHub's limit on API calls is used up ({'5,000 an hour with this token' if token else '60 an hour without a token'}); "
                       f"it resets at {when}" + ("" if token else ". Set GITHUB_TOKEN in the shell to lift it"))
    if err.code == 401:
        return Refused("GitHub did not accept the token (401); check it, or start again without one")
    if err.code == 404:
        return Refused(f"GitHub has no public {what}")
    return Refused(f"GitHub answered {err.code} for {what}")


def _json(path: str, token: str | None, deadline: float, what: str, api: str = API):
    with _open(path, token, deadline, what, api) as resp:
        return json.loads(resp.read(4 * 1024 * 1024))


def who(token: str, api: str = API) -> dict:
    """Who a token belongs to (GET /user): the login and what the token may read, as a connector shows it."""
    with _open("/user", token, time.monotonic() + SECONDS, "user for this token", api) as resp:
        got, scopes = json.loads(resp.read(1024 * 1024)), resp.headers.get("X-OAuth-Scopes")
    return {"login": got.get("login"), "name": got.get("name"), "scopes": [s.strip() for s in (scopes or "").split(",") if s.strip()]}


def repository(full: str, token: str | None = None, deadline: float | None = None, api: str = API) -> dict:
    """What the API says of one repository: its own name, whether it is public, its size. Refuses one that is not public or is too large."""
    owner, repo = parse(full)
    if repo is None:
        raise Refused(f"{full!r} names an owner, not a repository")
    got = _json(f"/repos/{owner}/{repo}", token, deadline or time.monotonic() + SECONDS, f"repository at github.com/{owner}/{repo}", api)
    name = got.get("full_name") or f"{owner}/{repo}"
    if got.get("private") or got.get("visibility", "public") != "public":
        raise Refused(f"github.com/{name} is not public; only public repositories are read")
    size = int(got.get("size") or 0)
    if size > MAX_REPO_KB:
        raise Refused(f"github.com/{name} is {size / 1024:.0f} MB by GitHub's count, over the {MAX_REPO_KB // 1024} MB this reads; nothing was downloaded")
    return {"repo": name, "size_kb": size, "branch": got.get("default_branch"), "pushed": (got.get("pushed_at") or "")[:10],
            "fork": bool(got.get("fork")), "archived": bool(got.get("archived"))}


def listing(owner: str, token: str | None = None, api: str = API) -> dict:
    """An owner's public repositories, not forks or archived ones, the most recently pushed first, at most LISTED of them."""
    owner, repo = parse(owner)
    if repo is not None:
        raise Refused(f"{owner}/{repo} names a repository, not an owner")
    got = _json(f"/users/{owner}/repos?type=owner&sort=pushed&direction=desc&per_page=100", token, time.monotonic() + SECONDS,
                f"owner at github.com/{owner}", api)
    if not isinstance(got, list):
        raise Refused(f"GitHub did not list the repositories of {owner}")
    public = [r for r in got if not r.get("private") and r.get("visibility", "public") == "public"]
    kept = [r for r in public if not r.get("fork") and not r.get("archived")]
    kept.sort(key=lambda r: r.get("pushed_at") or "", reverse=True)
    login = next((r["owner"]["login"] for r in got if (r.get("owner") or {}).get("login")), owner)
    return {"owner": login, "seen": len(public), "forks": sum(1 for r in public if r.get("fork")),
            "archived": sum(1 for r in public if r.get("archived") and not r.get("fork")),
            "repos": [{"name": r["name"], "pushed": (r.get("pushed_at") or "")[:10], "size_kb": int(r.get("size") or 0)}
                      for r in kept[:LISTED] if REPO.fullmatch(r.get("name") or "")]}


# ---- downloading and unpacking

class _Limited:
    """The download as a stream: no more than MAX_DOWNLOAD, and no read once the time is up."""

    def __init__(self, raw, deadline: float):
        self.raw, self.deadline, self.read_so_far = raw, deadline, 0

    def read(self, n: int = -1) -> bytes:
        _left(self.deadline)
        data = self.raw.read(n if n and n > 0 else 1 << 16)
        self.read_so_far += len(data)
        if self.read_so_far > MAX_DOWNLOAD:
            raise Refused(f"the download passed {MAX_DOWNLOAD // (1024 * 1024)} MB; gave up, and nothing was kept")
        return data


def unpack(stream, dest: Path, deadline: float) -> dict:
    """Unpack a gzipped tarball as GitHub makes them (one top folder) into `dest`, within the limits.

    Unpacks into a hidden folder beside `dest` and moves it into place only when done, so a download that gives up
    leaves nothing behind. Returns what was unpacked, what was left out, whether it stopped early, and the commit the
    archive records.
    """
    dest = Path(dest)
    part = dest.parent / f".{dest.name}.part-{secrets.token_hex(4)}"
    part.mkdir(parents=True)
    try:
        got = _unpack(_Limited(stream, deadline), part, deadline)
        if dest.exists():
            shutil.rmtree(dest)
        part.rename(dest)
        return got
    except BaseException:
        shutil.rmtree(part, ignore_errors=True)
        raise


def _unpack(stream, into: Path, deadline: float) -> dict:
    files = size = 0
    top = commit = stopped = None
    left_out: Counter = Counter()
    try:
        with tarfile.open(fileobj=stream, mode="r|gz") as tar:
            for member in tar:
                _left(deadline)
                commit = commit or tar.pax_headers.get("comment")
                name = member.name
                parts = PurePosixPath(name).parts
                if name.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", name):
                    left_out["absolute path"] += 1
                    continue
                if ".." in parts:
                    left_out["path with '..'"] += 1
                    continue
                if member.issym() or member.islnk():
                    left_out["link"] += 1
                    continue
                if not (member.isfile() or member.isdir()):
                    left_out["special file"] += 1
                    continue
                if not parts:
                    continue
                top = top or parts[0]
                if parts[0] != top:
                    left_out["outside the archive's folder"] += 1
                    continue
                rest = [p for p in parts[1:] if p != "."]
                if not rest:
                    continue
                if any(p.lower() == ".git" for p in rest):
                    left_out[".git"] += 1
                    continue
                inside = member.replace(name="/".join(rest), deep=False)
                if member.isdir():
                    tar.extract(inside, into, filter="data")
                    continue
                if member.size > MAX_FILE:
                    left_out["file over 1 MB"] += 1
                    continue
                if files >= MAX_FILES:
                    stopped = f"stopped at {MAX_FILES:,} files"
                    break
                if size + member.size > MAX_BYTES:
                    stopped = f"stopped at {MAX_BYTES // (1024 * 1024)} MB"
                    break
                tar.extract(inside, into, filter="data")
                files += 1
                size += member.size
    except tarfile.TarError as err:
        raise Refused(f"the archive could not be unpacked safely ({type(err).__name__}: {err}); nothing was kept") from None
    if commit is None and top and re.search(r"-([0-9a-f]{7,40})$", top):
        commit = re.search(r"-([0-9a-f]{7,40})$", top).group(1)
    return {"files": files, "bytes": size, "left_out": dict(sorted(left_out.items())), "stopped": stopped, "commit": commit}


def download(full: str, dest: Path, token: str | None = None, api: str = API) -> dict:
    """Download a public repository's default branch into `dest` and unpack it within the limits. Nothing in it is run.

    Returns what the journal records: the repository, the commit, when, and what was unpacked and left out.
    """
    deadline = time.monotonic() + SECONDS
    info = repository(full, token, deadline, api)
    with _open(f"/repos/{info['repo']}/tarball", token, deadline, f"tarball of github.com/{info['repo']}", api) as resp:
        got = unpack(resp, Path(dest), deadline)
    return {"repo": info["repo"], "commit": got.pop("commit"), "size_kb": info["size_kb"], "branch": info["branch"],
            "downloaded": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), **got}
