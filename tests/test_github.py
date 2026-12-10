"""Public GitHub repositories and live DNS reads as leads, with no network.

    uv run python -m unittest tests.test_github

Every tarball here is built in the test, and GitHub is a fake that answers from memory: nothing is fetched.
The owner, its repositories and the token are constructed for the test; no such owner exists. Standard library
only. Each test works in a temporary folder and leaves nothing behind.
"""
from __future__ import annotations

import contextlib
import email.message
import io
import json
import os
import sys
import tarfile
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import github  # noqa: E402
import investigations  # noqa: E402
import lead  # noqa: E402

COMMIT = "0123456789abcdef0123456789abcdef01234567"
TOKEN = "test-token-7f3a9c-never-written"   # constructed; it opens nothing
OWNER = "sample-owner"                       # constructed; no such GitHub owner is asked


def tarball(members: list[tuple], top: str = f"{OWNER}-shop-{COMMIT[:7]}", comment: str | None = COMMIT) -> bytes:
    """A gzipped tarball shaped as GitHub makes them: a pax comment with the commit, one top folder.

    Each member is (kind, name, payload): kind is file, dir, symlink, hardlink or fifo; a name that starts with '/'
    or holds '..' is put in as it is, and any other is put under the top folder.
    """
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz", format=tarfile.PAX_FORMAT,
                      pax_headers={"comment": comment} if comment else None) as tar:
        top_dir = tarfile.TarInfo(top + "/")
        top_dir.type = tarfile.DIRTYPE
        tar.addfile(top_dir)
        for kind, name, payload in members:
            info = tarfile.TarInfo(name if name.startswith("/") or ".." in name else f"{top}/{name}")
            data = None
            if kind == "file":
                data = payload if isinstance(payload, bytes) else payload.encode()
                info.size = len(data)
            elif kind == "dir":
                info.type = tarfile.DIRTYPE
            elif kind == "symlink":
                info.type, info.linkname = tarfile.SYMTYPE, payload
            elif kind == "hardlink":
                info.type, info.linkname = tarfile.LNKTYPE, payload
            elif kind == "fifo":
                info.type = tarfile.FIFOTYPE
            tar.addfile(info, io.BytesIO(data) if data is not None else None)
    return out.getvalue()


def files_under(folder: Path) -> list[str]:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file() or p.is_symlink())


class NamesTest(unittest.TestCase):
    def test_owner_and_repository_forms(self) -> None:
        for given, want in (("sample-owner", ("sample-owner", None)), ("sample-owner/shop", ("sample-owner", "shop")),
                            ("github.com/sample-owner/shop", ("sample-owner", "shop")),
                            ("https://github.com/sample-owner/shop.git", ("sample-owner", "shop")),
                            ("https://www.github.com/sample-owner/", ("sample-owner", None)), ("a/b.c_d-e", ("a", "b.c_d-e"))):
            self.assertEqual(github.parse(given), want, given)

    def test_anything_else_is_refused(self) -> None:
        for given in ("", "gitlab.com/a/b", "http://github.com/a/b", "https://github.com.evil.example/a/b", "github.com",
                      "a/b/tree/main", "a/b?ref=x", "../etc", "a/..", "a/.hidden", "-a", "a-", "a b", "a\n/b", "git@github.com:a/b",
                      "a" * 40, "a/" + "b" * 101, "https://github.com/a/b/../../c"):
            with self.assertRaises(github.Refused, msg=repr(given)):
                github.parse(given)

    def test_redirects_stay_on_github(self) -> None:
        handler = github._OnlyGitHub(TOKEN)
        req = urllib.request.Request("https://api.github.com/repos/a/b/tarball")
        req.add_unredirected_header("Authorization", f"Bearer {TOKEN}")
        for elsewhere in ("https://evil.example/a.tar.gz", "http://codeload.github.com/a/b", "https://codeload.github.com.evil.example/x"):
            with self.assertRaises(github.Refused, msg=elsewhere):
                handler.redirect_request(req, None, 302, "Found", {}, elsewhere)
        codeload = handler.redirect_request(req, None, 302, "Found", {}, "https://codeload.github.com/a/b/legacy.tar.gz/main")
        self.assertNotIn("Authorization", {**codeload.headers, **codeload.unredirected_hdrs})
        moved = handler.redirect_request(req, None, 301, "Moved", {}, "https://api.github.com/repositories/1/tarball")
        self.assertEqual(moved.unredirected_hdrs.get("Authorization"), f"Bearer {TOKEN}")
        self.assertNotIn("Authorization", moved.headers)


class UnpackTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.dest = self.root / "repos" / "shop"
        (self.root / "repos").mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def unpack(self, data: bytes, deadline: float | None = None) -> dict:
        return github.unpack(io.BytesIO(data), self.dest, deadline or time.monotonic() + 60)

    def test_a_plain_archive_lands_without_its_top_folder(self) -> None:
        got = self.unpack(tarball([("dir", "src", None), ("file", "src/app.py", "print('never run')\n"), ("file", "README.md", "# shop\n")]))
        self.assertEqual(files_under(self.dest), ["README.md", "src/app.py"])
        self.assertEqual((got["files"], got["commit"], got["stopped"], got["left_out"]), (2, COMMIT, None, {}))

    def test_the_commit_falls_back_to_the_folder_name(self) -> None:
        self.assertEqual(self.unpack(tarball([("file", "a.txt", "a")], comment=None))["commit"], COMMIT[:7])

    def test_links_absolute_paths_dots_and_special_files_are_left_out(self) -> None:
        got = self.unpack(tarball([
            ("file", "kept.txt", "kept"),
            ("symlink", "passwd", "/etc/passwd"),
            ("symlink", "inside", "kept.txt"),
            ("hardlink", "hard", "/etc/hosts"),
            ("file", "/tmp/absolute-escape.txt", "x"),
            ("file", f"{OWNER}-shop-{COMMIT[:7]}/../../dots-escape.txt", "x"),
            ("file", "../dots-escape-2.txt", "x"),
            ("fifo", "pipe", None),
            ("file", ".git/config", "[core]\n\tfsmonitor = touch /tmp/never\n"),
            ("file", "sub/.git/HEAD", "ref: refs/heads/main\n"),
        ]))
        self.assertEqual(files_under(self.dest), ["kept.txt"])
        self.assertFalse(any(p.is_symlink() for p in self.root.rglob("*")))
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["repos"])  # nothing landed beside the folder
        self.assertEqual(sorted(p.name for p in (self.root / "repos").iterdir()), ["shop"])
        self.assertFalse(Path("/tmp/absolute-escape.txt").exists())
        self.assertEqual(got["left_out"], {".git": 2, "absolute path": 1, "link": 3, "path with '..'": 2, "special file": 1})

    def test_a_file_over_1_mb_is_left_out(self) -> None:
        got = self.unpack(tarball([("file", "big.bin", b"\0" * (github.MAX_FILE + 1)), ("file", "edge.bin", b"\0" * github.MAX_FILE),
                                   ("file", "small.txt", "s")]))
        self.assertEqual(files_under(self.dest), ["edge.bin", "small.txt"])
        self.assertEqual(got["left_out"], {"file over 1 MB": 1})

    def test_it_stops_at_20000_files(self) -> None:
        got = self.unpack(tarball([("file", f"f/{n:05}.txt", "") for n in range(github.MAX_FILES + 3)]))
        self.assertEqual(got["files"], github.MAX_FILES)
        self.assertEqual(len(files_under(self.dest)), github.MAX_FILES)
        self.assertEqual(got["stopped"], "stopped at 20,000 files")

    def test_it_stops_at_256_mb(self) -> None:
        with mock.patch.object(github, "MAX_BYTES", 2500):
            got = self.unpack(tarball([("file", f"{n}.bin", b"\0" * 1000) for n in range(5)]))
        self.assertEqual((got["files"], got["bytes"]), (2, 2000))
        self.assertEqual(files_under(self.dest), ["0.bin", "1.bin"])
        self.assertIn("stopped at", got["stopped"])

    def test_it_gives_up_after_the_time_and_keeps_nothing(self) -> None:
        with self.assertRaises(github.Refused) as caught:
            self.unpack(tarball([("file", "a.txt", "a")]), deadline=time.monotonic() - 1)
        self.assertIn("60 seconds", str(caught.exception))
        self.assertEqual(list((self.root / "repos").iterdir()), [])

    def test_a_download_past_the_limit_gives_up_and_keeps_nothing(self) -> None:
        with mock.patch.object(github, "MAX_DOWNLOAD", 200), self.assertRaises(github.Refused):
            self.unpack(tarball([("file", f"{n}.bin", os.urandom(300)) for n in range(3)]))
        self.assertEqual(list((self.root / "repos").iterdir()), [])

    def test_a_broken_archive_keeps_nothing(self) -> None:
        whole = tarball([("file", "a.txt", "a"), ("file", "noise.bin", os.urandom(64 * 1024))])
        with self.assertRaises(github.Refused):
            self.unpack(whole[: len(whole) // 2])
        self.assertEqual(list((self.root / "repos").iterdir()), [])


# ---- a fake GitHub, answering from memory

WEB = [("file", "package.json", '{"name": "shop-web", "private": true}\n'),
       ("file", "src/api.ts", '// Constructed for a test.\nconst API = "https://shop-api.fly.dev";\nexport const get = (p: string) => fetch(API + p);\n')]
API = [("file", "fly.toml", '# Constructed for a test.\napp = "shop-api"\nprimary_region = "cdg"\n'),
       ("file", "package.json", '{"name": "shop-api", "private": true}\n'),
       ("file", "src/index.ts", 'export const port = 8080;\n')]
DOCS = [("file", "README.md", "# Constructed for a test.\n")]


class FakeGitHub:
    """Answers the three requests github.py makes, records what it was asked and with which headers, and fails if asked again when closed."""

    def __init__(self) -> None:
        self.repos = {
            "shop-web": {"size": 120, "pushed_at": "2026-12-08T10:00:00Z", "files": WEB},
            "shop-api": {"size": 80, "pushed_at": "2026-12-09T09:00:00Z", "files": API},
            "docs": {"size": 10, "pushed_at": "2026-11-01T09:00:00Z", "files": DOCS},
            "old-thing": {"size": 10, "pushed_at": "2026-01-01T00:00:00Z", "archived": True, "files": DOCS},
            "someone-elses": {"size": 10, "pushed_at": "2026-12-09T12:00:00Z", "fork": True, "files": DOCS},
        }
        self.asked: list[str] = []
        self.headers: list[dict] = []
        self.closed = False
        self.limited = False

    def opener(self, token, api=github.API):
        fake = self

        class Opener:
            def open(self, req, timeout=None):
                return fake.answer(req)
        return Opener()

    def answer(self, req):
        if self.closed:
            raise AssertionError(f"the network was asked for {req.full_url}")
        path = req.full_url.removeprefix(github.API)
        self.asked.append(path)
        self.headers.append({"headers": dict(req.headers), "unredirected": dict(req.unredirected_hdrs)})
        if self.limited:
            hdrs = email.message.Message()
            hdrs["X-RateLimit-Remaining"], hdrs["X-RateLimit-Reset"] = "0", "1765300000"
            raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", hdrs, io.BytesIO(b"{}"))
        if path.startswith(f"/users/{OWNER}/repos"):
            return io.BytesIO(json.dumps([self.record(n) for n in self.repos]).encode())
        parts = path.split("/")
        if len(parts) >= 4 and parts[1] == "repos" and parts[2] == OWNER and parts[3] in self.repos:
            if len(parts) == 4:
                return io.BytesIO(json.dumps(self.record(parts[3])).encode())
            if parts[4:] == ["tarball"]:
                return io.BytesIO(tarball(self.repos[parts[3]]["files"], top=f"{OWNER}-{parts[3]}-{COMMIT[:7]}"))
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", email.message.Message(), io.BytesIO(b"{}"))

    def record(self, name: str) -> dict:
        r = self.repos[name]
        return {"name": name, "full_name": f"{OWNER}/{name}", "owner": {"login": OWNER}, "private": False, "visibility": "public",
                "size": r["size"], "default_branch": "main", "pushed_at": r["pushed_at"], "fork": r.get("fork", False),
                "archived": r.get("archived", False)}


def no_live_read(host, today=None):
    raise AssertionError(f"a live DNS read of {host} was made")


class GrowTest(unittest.TestCase):
    """An owner grown one repository at a time: from lead directly (as the command line does) and through investigations.py."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.fake = FakeGitHub()
        self.patch = mock.patch.object(github, "_opener", self.fake.opener)
        self.patch.start()
        self.no_dns = mock.patch.object(lead, "live_read", no_live_read)
        self.no_dns.start()

    def tearDown(self) -> None:
        self.no_dns.stop()
        self.patch.stop()
        self.tmp.cleanup()

    def assert_never_written(self, *also: str) -> None:
        for path in self.root.rglob("*"):
            if path.is_file():
                self.assertNotIn(TOKEN.encode(), path.read_bytes(), path)
        for text in also:
            self.assertNotIn(TOKEN, text)

    def test_an_owner_grows_one_repository_at_a_time(self) -> None:
        folder, store, journal = self.root / "run", self.root / "grown.live", self.root / "run.jsonl"
        world = lead.run_world(folder)
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            entry = lead.start("github", f"github.com/{OWNER}", store, journal, world=world, token=TOKEN)
            self.assertEqual([r["name"] for r in entry["listed"]], ["shop-api", "shop-web", "docs"])  # no fork, no archived; most recent first
            self.assertEqual(self.fake.asked, [f"/users/{OWNER}/repos?type=owner&sort=pushed&direction=desc&per_page=100"])
            ids = [e["id"] for e in lead.frontier(store)]
            self.assertEqual(ids[:3], [f"repo:{OWNER}/shop-api", f"repo:{OWNER}/shop-web", f"repo:{OWNER}/docs"])
            self.assertFalse(any((folder / "repos").glob("*")))  # nothing is downloaded before it is followed

            web = lead.follow(f"repo:{OWNER}/shop-web", store, token=TOKEN)
            self.assertEqual(web["move"]["github"]["commit"], COMMIT)
            self.assertEqual(web["move"]["path"], lead.shown(folder / "repos" / "shop-web"))
            self.assertEqual(web["after"]["repos"], ["shop-web"])
            app = next(e for e in lead.frontier(store) if e["id"] == "app:shop-api")
            self.assertIn(f"repo:{OWNER}/shop-api", app["why"])
            # find-app searches the repositories this run downloaded: shop-api is not one yet
            self.assertEqual(lead.declared_on_disk("shop-api", world)[0], [])
            found = lead.follow("app:shop-api", store)
            self.assertTrue(found["move"]["nothing"])

            api = lead.follow(f"repo:{OWNER}/shop-api", store, token=TOKEN)
            self.assertEqual(api["after"]["repos"], ["shop-api", "shop-web"])
            self.assertIn("shop-web -> shop-api", api["after"]["calls"])
            self.assertEqual(lead.declared_on_disk("shop-api", world)[0], [("shop-api", "fly.toml", 2)])
            self.assertNotIn("app:shop-api", [e["id"] for e in lead.frontier(store)])
        tarballs = [p for p in self.fake.asked if p.endswith("/tarball")]
        self.assertEqual(tarballs, [f"/repos/{OWNER}/shop-web/tarball", f"/repos/{OWNER}/shop-api/tarball"])
        # the token went to api.github.com in a header that a redirect does not pass on, and nowhere else
        for sent in self.fake.headers:
            self.assertEqual(sent["unredirected"].get("Authorization"), f"Bearer {TOKEN}")
            self.assertNotIn("Authorization", sent["headers"])

        # a replay reads what was downloaded and never asks the network
        self.fake.closed = True
        grown, replayed = lead.counts(store), lead.replay(journal, self.root / "replay.live")["counts"]
        for key in ("nodes", "relationships", "repos", "calls", "services"):
            self.assertEqual(grown[key], replayed[key], key)
        conn = lead.relate.connect(str(store), read_only=True)
        try:
            repo = dict(next(iter(conn.execute("MATCH (r:Repo {name: 'shop-web'}) RETURN r.url AS url, r.commit AS commit"))))
        finally:
            conn.close()
        self.assertEqual(repo, {"url": f"https://github.com/{OWNER}/shop-web", "commit": COMMIT[:12]})
        self.assert_never_written(said.getvalue(), json.dumps(web, default=str), json.dumps(api, default=str))

    def test_through_an_investigation_with_and_without_a_token(self) -> None:
        data = self.root / "data"
        meta = investigations.start_lead(data, "judge", "github", f"https://github.com/{OWNER}/", token=TOKEN)
        self.assertNotIn("note", meta)
        self.assertTrue(meta["live"])
        folder = data / meta["id"]
        done = investigations.follow(data, "judge", meta["id"], f"repo:{OWNER}/shop-web", token=TOKEN)
        self.assertEqual(done["after"]["repos"], ["shop-web"])
        self.assertTrue((folder / "repos" / "shop-web" / "src" / "api.ts").is_file())
        self.assertEqual(lead.on_disk(investigations.world(folder))["shop-web"], (folder / "repos" / "shop-web").resolve())
        done = investigations.follow(data, "judge", meta["id"], f"repo:{OWNER}/shop-api", token=TOKEN)
        self.assertEqual(done["after"]["repos"], ["shop-api", "shop-web"])
        self.assertIn("shop-web -> shop-api", done["after"]["calls"])
        with self.assertRaises(investigations.Refused):
            investigations.follow(data, "someone else", meta["id"], f"repo:{OWNER}/shop-api")
        self.assert_never_written()

        plain = investigations.start_lead(data, "judge", "github", f"{OWNER}/docs")
        self.assertIn("60 API calls an hour", plain["note"])
        done = investigations.follow(data, "judge", plain["id"], f"repo:{OWNER}/docs")
        self.assertTrue(any("60 API calls an hour" in line for line in done["said"]))

    def test_a_large_or_missing_repository_is_refused_before_any_download(self) -> None:
        self.fake.repos["docs"]["size"] = github.MAX_REPO_KB + 1
        with self.assertRaises(investigations.Refused) as caught:
            investigations.start_lead(self.root / "data", "judge", "github", f"{OWNER}/docs")
        self.assertIn("over the 50 MB", str(caught.exception))
        with self.assertRaises(investigations.Refused):
            investigations.start_lead(self.root / "data", "judge", "github", f"{OWNER}/no-such-repo")
        self.assertEqual(list((self.root / "data").iterdir()), [])  # a refused start leaves no folder
        self.assertFalse(any(p.endswith("/tarball") for p in self.fake.asked))

    def test_a_listed_repository_over_50_mb_is_not_offered(self) -> None:
        self.fake.repos["docs"]["size"] = github.MAX_REPO_KB + 1
        data = self.root / "data"
        meta = investigations.start_lead(data, "judge", "github", OWNER)
        folder = data / meta["id"]
        entry = next(e for e in lead.frontier(investigations.store_of(folder, meta)) if e["id"] == f"repo:{OWNER}/docs")
        self.assertFalse(entry["follow"])
        self.assertIn("over the 50 MB", entry["why"])
        asked = len(self.fake.asked)
        with self.assertRaises(investigations.Refused):
            investigations.follow(data, "judge", meta["id"], f"repo:{OWNER}/docs")
        self.assertEqual(len(self.fake.asked), asked)  # refused from the listing, with no call to GitHub

    def test_the_hourly_limit_is_said_plainly(self) -> None:
        self.fake.limited = True
        with self.assertRaises(investigations.Refused) as caught:
            investigations.start_lead(self.root / "data", "judge", "github", OWNER)
        self.assertIn("60 an hour without a token", str(caught.exception))

    def test_a_name_on_disk_already_is_not_downloaded(self) -> None:
        self.fake.repos["praxanto-web"] = {"size": 10, "pushed_at": "2026-12-09T13:00:00Z", "files": DOCS}
        data = self.root / "data"
        meta = investigations.start_lead(data, "judge", "github", OWNER)
        with self.assertRaises(investigations.Refused) as caught:
            investigations.follow(data, "judge", meta["id"], f"repo:{OWNER}/praxanto-web")
        self.assertIn("fixtures/reference-stack/praxanto-web", str(caught.exception))

    def test_a_replay_without_the_downloaded_files_is_refused(self) -> None:
        folder, store, journal = self.root / "run", self.root / "grown.live", self.root / "run.jsonl"
        lead.start("github", f"{OWNER}/docs", store, journal, world=lead.run_world(folder))
        lead.follow(f"repo:{OWNER}/docs", store)
        for path in sorted((folder / "repos" / "docs").rglob("*"), reverse=True):
            path.unlink() if path.is_file() else path.rmdir()
        (folder / "repos" / "docs").rmdir()
        self.fake.closed = True
        with self.assertRaises(lead.Refused) as caught:
            lead.replay(journal, self.root / "replay.live")
        self.assertIn(COMMIT, str(caught.exception))

    def test_a_github_lead_needs_a_folder_of_its_own(self) -> None:
        with self.assertRaises(lead.Refused):
            lead.start("github", OWNER, self.root / "grown.live", self.root / "run.jsonl")
        self.assertEqual(self.fake.asked, [])


class LiveDnsTest(unittest.TestCase):
    """resolve-host makes a new public DNS read in an investigation, and only folds in saved ones in the default World."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    @staticmethod
    def fake_read(host, today=None):
        return {"host": host, "read": today or "2026-12-09", "by": "a fake resolver, for a test", "asked": [], "status": "no address",
                "chain": [host], "addresses": [], "unmatched": {"IPv4": 0, "IPv6": 0}, "lists": {}}

    def test_a_hostname_is_read_saved_and_replayed(self) -> None:
        data = self.root / "data"
        with mock.patch.object(lead, "live_read", self.fake_read):
            meta = investigations.start_lead(data, "judge", "host", "Shop.Example.ORG.")
            folder = data / meta["id"]
            entry = next(e for e in lead.frontier(investigations.store_of(folder, meta), world=investigations.world(folder))
                         if e["id"] == "host:shop.example.org")
            self.assertIsNone(entry["snapshot"])
            self.assertIn("makes one now", entry["why"])
            done = investigations.follow(data, "judge", meta["id"], "host:shop.example.org")
        self.assertTrue(done["move"]["new_read"])
        self.assertTrue((folder / "reads" / "dns" / "shop.example.org.json").is_file())
        self.assertEqual(done["after"]["resolutions"], ["shop.example.org"])
        with mock.patch.object(lead, "live_read", no_live_read):
            replayed = lead.replay(folder / "journal.jsonl", self.root / "replay.live", world=investigations.world(folder))["counts"]
        self.assertEqual(replayed["resolutions"], ["shop.example.org"])
        self.assertEqual(replayed["nodes"], done["after"]["nodes"])

    def test_names_that_are_not_public_are_refused(self) -> None:
        for name in ("localhost", "shop.example", "10.0.0.1", "../../etc", "printer.local", "a_b.org"):
            with self.assertRaises(investigations.Refused, msg=name):
                investigations.start_lead(self.root / "data", "judge", "host", name)

    def test_the_default_world_makes_no_new_read(self) -> None:
        store, journal = self.root / "grown.live", self.root / "run.jsonl"
        with mock.patch.object(lead, "live_read", no_live_read):
            lead.start("host", "afterflow.stream", store, journal)
            hosts = [e for e in lead.frontier(store) if e["kind"] == "host"]
        self.assertEqual(hosts, [])  # in a World that reads live, the lead's own hostname would be here
        self.assertNotIn("folder", lead.read_journal(journal)[0])


if __name__ == "__main__":
    unittest.main()
