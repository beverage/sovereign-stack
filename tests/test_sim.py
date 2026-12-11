"""The simulated providers (sim/), read at the wire by the real readers, and a simulated workspace grown from its connectors.

    uv run python -m unittest tests.test_sim
"""
from __future__ import annotations

import datetime
import filecmp
import json
import shutil
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import blast  # noqa: E402
import github  # noqa: E402
import investigations as inv  # noqa: E402
import lead  # noqa: E402
import map as map_page  # noqa: E402
import queries  # noqa: E402
import relate  # noqa: E402
import sim  # noqa: E402
from account import aws, cloudflare  # noqa: E402


def get(url: str, token: str | None = None) -> tuple[int, dict, bytes]:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"} if token else {})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers), err.read()


class Fakes(unittest.TestCase):
    def test_every_answer_says_it_is_simulated(self) -> None:
        api, token = sim.github("praxanto")
        for url, tok in ((api + "/user", token), (api + "/users/praxanto/repos", None), (api + "/nope", None),
                         (sim.cloudflare("praxanto")[0] + "/zones", sim.cloudflare("praxanto")[1])):
            _, headers, _ = get(url, tok)
            self.assertIn("no such company", headers.get("X-Simulated", ""), url)

    def test_the_github_reader_reads_the_fake(self) -> None:
        api, token = sim.github("praxanto")
        self.assertEqual(get(api + "/user")[0], 401, "who a token is needs the token")
        self.assertEqual(get(api + "/user", "not-the-token")[0], 401)
        self.assertEqual(github.who(token, api)["login"], "praxanto")
        listed = github.listing("praxanto", token, api)
        self.assertEqual(len(listed["repos"]), 6)
        self.assertEqual(listed["repos"][0]["name"], "praxanto-web", "the most recently pushed first")
        self.assertEqual(listed["repos"][-1]["name"], "praxanto-reminders")
        with self.assertRaises(github.Refused):
            github.repository("praxanto/no-such-repo", token, api=api)

    def test_a_tarball_unpacks_to_the_fixture_and_is_the_same_each_time(self) -> None:
        api, token = sim.github("praxanto")
        with tempfile.TemporaryDirectory() as tmp:
            got = github.download("praxanto/praxanto-gateway", Path(tmp) / "praxanto-gateway", token, api)
            again = github.download("praxanto/praxanto-gateway", Path(tmp) / "again", token, api)
            same = filecmp.dircmp(Path(tmp) / "praxanto-gateway", ROOT / "fixtures" / "reference-stack" / "praxanto-gateway")
            self.assertFalse(same.left_only or same.right_only or same.diff_files)
        self.assertEqual(got["commit"], again["commit"])
        self.assertEqual(got["left_out"], {})

    def test_the_cloudflare_read_is_the_constructed_read(self) -> None:
        api, token = sim.cloudflare("praxanto")
        self.assertEqual(cloudflare.verify(token, api), {"status": "active", "zones": ["praxanto.example"]})
        with self.assertRaises(SystemExit):
            cloudflare.verify("not-the-token", api)
        snaps = cloudflare.collect(None, token, api)
        constructed = json.loads((ROOT / "fixtures" / "accounts" / "cloudflare-praxanto.json").read_text())
        self.assertEqual(len(snaps), 1)
        self.assertEqual(snaps[0]["zones"], constructed["zones"], "the reader keeps from the fake exactly what the constructed read holds")

    def test_a_bad_path_is_answered_not_raised(self) -> None:
        for path in ("/sim/", "/sim/nobody/github/user", "/sim/praxanto/github/users/praxanto/repos?page=x&per_page=-1",
                     "/sim/praxanto/cloudflare/client/v4/zones/zz/dns_records"):
            status, _, _, _ = sim.answer(path, {"Authorization": "Bearer " + sim.cloudflare("praxanto")[1]})
            self.assertIn(status, (200, 401, 404), path)


class SimulatedAWS(unittest.TestCase):
    """Signature Version 4 in the standard library, checked against AWS's published examples, and the AWS fake that checks it."""

    def test_signing_matches_aws_examples(self) -> None:
        now, key, secret = datetime.datetime(2015, 8, 30, 12, 36), "AKIDEXAMPLE", "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY"
        for url, region, service, headers, signature in (
                ("https://example.amazonaws.com/", "us-east-1", "service", None,
                 "5fa00fa31553b73ebf1942676e86291e8372ff2a2260956d9b8aae1d763fbf31"),  # get-vanilla
                ("https://example.amazonaws.com/?Param2=value2&Param1=value1", "us-east-1", "service", None,
                 "b97d918cfa904a5beff61c982a1b6f458b799221646efd99d3219ec94cdf2500"),  # get-vanilla-query-order-key-case
                ("https://iam.amazonaws.com/?Action=ListUsers&Version=2010-05-08", "us-east-1", "iam",
                 {"Content-Type": "application/x-www-form-urlencoded; charset=utf-8"},
                 "5d672d79c15b13162d9279b0855cfba6789a8edb4c82c400e06b5924a6f2b5d7")):  # the IAM ListUsers example
            self.assertTrue(aws.sign("GET", url, region, service, key, secret, headers=headers, now=now)["Authorization"].endswith(signature), url)

    def test_the_reader_reads_the_account(self) -> None:
        api, creds = sim.aws("praxanto")
        read = aws.collect(creds, "eu-west-3", ["eu-west-3"], api, today="2026-12-10")
        self.assertEqual((read["org"], read["identity"]), ("444455556666", {"kind": "assumed-role", "name": "praxanto-readonly"}))
        self.assertEqual([(r["type"], r["name"], r["region"]) for r in read["resources"]], [("s3:bucket", "praxanto-exports", "us-east-1")])
        self.assertEqual(read["global_resources"], 1, "the IAM role is counted, not kept")
        [profile] = read["profiles"]  # the account's own profile; the system-defined one it copies is not the account's
        self.assertEqual((profile["name"], profile["model"]), ("praxanto-assistant", ["anthropic.claude-sonnet-5-5"]))
        self.assertEqual(profile["destinations"], ["eu-central-1", "eu-north-1", "eu-south-1", "eu-south-2", "eu-west-1", "eu-west-3"])
        self.assertNotIn(creds["secret"], json.dumps(read), "the secret signs; it is never kept")

    def test_a_request_not_signed_with_the_scenario_key_is_refused(self) -> None:
        api, creds = sim.aws("praxanto")
        for bad in ({**creds, "secret": "not-the-secret"}, {**creds, "key_id": "SOMEONEELSESKEY"}):
            with self.assertRaises(aws.Refused):
                aws.who(bad, api)
        with self.assertRaises(aws.Refused):  # Resource Explorer answers only where the account's index is
            aws.resources(creds, "us-east-1", api)
        old = aws.sign("GET", "http://x/", "eu-west-3", "bedrock", creds["key_id"], creds["secret"],
                       now=datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=1))
        status, _, body, headers = sim.answer("/sim/praxanto/aws/bedrock.eu-west-3.amazonaws.com/inference-profiles",
                                              {"Host": "x", **old})
        self.assertEqual(status, 403)
        self.assertIn(b"expired", body)
        self.assertIn("X-Simulated", headers)


class Workspace(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.mkdtemp()
        cls.data = Path(cls.tmp)
        meta = inv.start_sim(cls.data, "judge", "praxanto")
        cls.iid, cls.folder = meta["id"], cls.data / meta["id"]
        cls.store = inv.store_of(cls.folder, meta)
        cls.empty = lead.frontier(cls.store, world=inv.world(cls.folder))
        for provider in ("github", "cloudflare", "aws", "fly", "vercel"):
            inv.attach(cls.data, "judge", cls.iid, provider)
        cls.first = [e["id"] for e in lead.frontier(cls.store, world=inv.world(cls.folder)) if e["follow"]]
        cls.moves = []
        for _ in range(30):
            todo = [e for e in lead.frontier(cls.store, world=inv.world(cls.folder)) if e["follow"] and not e["searched"]]
            if not todo:
                break
            # a token passed in is never sent to a fake: the fake refuses any but its own, so these moves would fail
            cls.moves.append(inv.follow(cls.data, "judge", cls.iid, todo[0]["id"], token="a-judge-s-real-token"))

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def q(self, cypher: str) -> list[dict]:
        conn = relate.connect(str(self.store), read_only=True)
        try:
            return [dict(r) for r in conn.execute(cypher)]
        finally:
            conn.close()

    def test_a_workspace_starts_from_its_connectors(self) -> None:
        self.assertEqual([e for e in self.empty if e["follow"]], [], "with no connector attached, nothing can be followed")
        self.assertEqual(self.first[0], "owner:praxanto", "listing the owner ranks first")
        self.assertIn("account:cloudflare:" + sim._hex("account", "Praxanto")[:8], self.first)
        self.assertIn("account:fly:praxanto", self.first)
        self.assertIn("account:aws:444455556666", self.first)
        self.assertIn("account:vercel:praxanto", self.first)
        with self.assertRaises(inv.Refused):
            inv.attach(self.data, "judge", self.iid, "github")
        with self.assertRaises(inv.Refused):
            inv.attach(self.data, "someone-else", self.iid, "cloudflare")

    def test_it_reads_only_its_own_folder(self) -> None:
        world = inv.world(self.folder)
        self.assertEqual(world.repos, (str(self.folder.resolve() / "repos" / "*"),))
        self.assertEqual(world.accounts, (self.folder.resolve() / "reads" / "accounts",))
        self.assertFalse(world.live_dns)

    def test_the_run_reaches_everything(self) -> None:
        kinds = [m["move"]["move"] for m in self.moves]
        self.assertEqual(kinds[0], "list-repos")
        self.assertEqual(kinds.count("scan-repo"), 6)
        self.assertEqual(kinds.count("read-account"), 4)
        self.assertEqual(lead.frontier(self.store, world=inv.world(self.folder))[0]["kind"], "question", "nothing left to follow")
        repos = {r["name"] for r in self.q("MATCH (r:Repo) RETURN r.name AS name")}
        self.assertIn("praxanto-reminders", repos, "only the GitHub listing reaches the worker nothing calls")
        self.assertEqual(len(repos), 6)
        self.assertEqual(self.q("MATCH (r:Repo) WHERE r.url IS NOT NULL RETURN r.name AS name"), [], "a simulated repository has no github.com page")

    def test_the_live_cloudflare_read_is_saved_and_finds_the_zone(self) -> None:
        saved = list((self.folder / "reads" / "accounts").glob("cloudflare-*.json"))
        self.assertEqual(len(saved), 1)
        read = json.loads(saved[0].read_text())
        self.assertTrue(read["constructed"])
        self.assertEqual(read["simulated"], "praxanto")
        self.assertEqual(self.q("MATCH (m:Move)-[:FOUND]->(z:Zone) RETURN z.name AS zone"), [{"zone": "praxanto.example"}])
        mail = {(r["t"], r["s"]) for r in self.q("MATCH (:Zone)-[r:RECEIVES_MAIL_AT|SENDS_MAIL_VIA|CERTIFICATES_FROM]->(s:Service) RETURN type(r) AS t, s.name AS s")}
        self.assertIn(("SENDS_MAIL_VIA", "Mailjet"), mail)
        self.assertIn(("CERTIFICATES_FROM", "GlobalSign"), mail)

    def test_the_live_aws_read_places_the_profile_and_the_bucket(self) -> None:
        saved = json.loads((self.folder / "reads" / "accounts" / "aws-444455556666.json").read_text())
        self.assertEqual((saved["constructed"], saved["simulated"]), (True, "praxanto"))
        self.assertNotIn(sim.scenario("praxanto")["aws"]["secret"], json.dumps(saved))
        where = {(r["d"], r["t"], r["g"]) for r in self.q("MATCH (:Account {key: 'aws:444455556666'})-[:RUNS]->(d:Deployment)-[i:RUNS_IN|STORES_IN]->(g:Region) "
                                                            "RETURN d.name AS d, type(i) AS t, g.code AS g")}
        self.assertEqual({g for d, t, g in where if t == "RUNS_IN"}, {"eu-central-1", "eu-north-1", "eu-south-1", "eu-south-2", "eu-west-1", "eu-west-3"})
        self.assertEqual({(d, g) for d, t, g in where if t == "STORES_IN"}, {("praxanto-exports", "us-east-1")})
        self.assertEqual(self.q("MATCH (g:Region) WHERE g.cloud = 'aws' AND NOT (g)-[:AT]->(:Place) RETURN g.code AS g"), [], "every AWS region has a place")
        joined = self.q("MATCH (a:Asset)-[:OBSERVED_AS]->(d:Deployment) WHERE d.account = 'aws:444455556666' RETURN a.repo AS repo, d.kind AS kind")
        self.assertEqual(joined, [{"repo": "praxanto-assistant", "kind": "inference profile"}], "the bucket is named by no file, so it stays unjoined")

    def test_what_breaks_shows_what_the_account_holds(self) -> None:
        answers = blast.build(self.store, "2026-12-10")["answers"]
        held = {h["name"]: h for h in answers["Amazon"]["held"]}
        self.assertEqual(sorted(held), ["praxanto-assistant", "praxanto-exports"])
        bucket, profile = held["praxanto-exports"], held["praxanto-assistant"]
        self.assertEqual((bucket["kind"], bucket["repos"], bucket["chain"]), ("bucket", [], ["AWS", "Amazon"]))
        self.assertEqual(bucket["regions"], [["us-east-1", "Northern Virginia", "STORES_IN"]])
        self.assertEqual((profile["repos"], profile["asked"]), (["praxanto-assistant"], ["eu-west-3"]))
        self.assertEqual([r[0] for r in profile["regions"]], ["eu-central-1", "eu-north-1", "eu-south-1", "eu-south-2", "eu-west-1", "eu-west-3"])
        self.assertEqual([h["chain"] for h in answers["Anthropic"]["held"]], [["Amazon Bedrock", "Claude models", "Anthropic"]],
                         "the profile serves Anthropic's model, so it is on Anthropic's answer too")
        conn = relate.connect(str(self.store), read_only=True)
        try:  # for one project, only what the read joins to it: the bucket belongs to the account
            self.assertEqual([h["name"] for h in queries.held(conn, "Amazon", "2026-12-10", repo="praxanto-assistant")], ["praxanto-assistant"])
            self.assertEqual(queries.held(conn, "Amazon", "2026-12-10", repo="praxanto-booking"), [])
        finally:
            conn.close()

    def test_where_it_runs_draws_what_the_account_holds(self) -> None:
        conn = relate.connect(str(self.store), read_only=True)
        try:
            held = [dict(r) for r in conn.execute(map_page.HELD)]
            chains = {dict(r)["service"] for r in conn.execute(map_page.CHAINS)}
        finally:
            conn.close()
        aws_held = [h for h in held if h["provider"] == "AWS"]
        self.assertEqual(sorted({(h["name"], h["rel"], h["service"]) for h in aws_held}),
                         [("praxanto-assistant", "RUNS_IN", "Amazon Bedrock"), ("praxanto-exports", "STORES_IN", "AWS")])
        bucket = next(h for h in aws_held if h["name"] == "praxanto-exports")
        self.assertEqual((bucket["code"], bucket["place"], bucket["repos"]), ("us-east-1", "Northern Virginia", []))
        profile = sorted((h["code"], h["repos"]) for h in aws_held if h["name"] == "praxanto-assistant")
        self.assertEqual([c for c, _ in profile], ["eu-central-1", "eu-north-1", "eu-south-1", "eu-south-2", "eu-west-1", "eu-west-3"])
        self.assertTrue(all(r == ["praxanto-assistant"] for _, r in profile), "joined to the code by name, in every region")
        self.assertTrue(any(h["provider"] == "Fly.io" for h in held), "the saved Fly.io read's machines are drawn too")
        self.assertLessEqual({"AWS", "Amazon Bedrock"}, chains)

    def test_a_region_only_the_account_names_is_joined_to_its_project(self) -> None:
        # The page counts a project at a pin when the read joins it there and its code does not put it there (n.ran):
        # the gateway's fly.toml names cdg, and the Fly.io read also runs a machine of it in fra.
        conn = relate.connect(str(self.store), read_only=True)
        try:
            held = [dict(r) for r in conn.execute(map_page.HELD)]
            coded = {(a["repo"], a["service"], a["code"]) for a in map(dict, conn.execute(map_page.ASSETS)) if a["code"]}
        finally:
            conn.close()
        only = sorted({(r, h["service"], h["code"]) for h in held for r in h["repos"] if (r, h["service"], h["code"]) not in coded})
        self.assertIn(("praxanto-gateway", "Fly.io", "fra"), only)
        self.assertIn(("praxanto-gateway", "Fly.io", "cdg"), coded)
        self.assertNotIn(("praxanto-billing", "Fly.io", "fra"), only, "billing's fly.toml names fra itself")
        self.assertEqual([x for x in only if x[1] == "Amazon Bedrock"],
                         [("praxanto-assistant", "Amazon Bedrock", c) for c in ("eu-central-1", "eu-north-1", "eu-south-1", "eu-south-2", "eu-west-1")],
                         "the profile may serve the assistant in five regions its code does not name")

    def test_an_account_read_alone_is_drawn_before_any_code(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        meta = inv.start_sim(tmp, "judge", "praxanto")
        inv.attach(tmp, "judge", meta["id"], "aws")
        inv.follow(tmp, "judge", meta["id"], "account:aws:444455556666")
        conn = relate.connect(str(inv.store_of(tmp / meta["id"], meta)), read_only=True)
        try:
            held = [dict(r) for r in conn.execute(map_page.HELD)]
            chains = {dict(r)["service"] for r in conn.execute(map_page.CHAINS)}
            repos = [dict(r) for r in conn.execute(map_page.REPOS)]
        finally:
            conn.close()
        self.assertEqual(repos, [])
        self.assertEqual(len(held), 7)  # the bucket, and the profile in six regions
        self.assertTrue(all(h["repos"] == [] and h["constructed"] for h in held))
        self.assertLessEqual({"AWS", "Amazon Bedrock"}, chains, "so the pins have a company behind them")

    def test_a_replay_gives_the_same_store_with_no_fake(self) -> None:
        out, was = Path(self.tmp) / "replay.live", list(sim._at)
        sim._at[:] = ["http://127.0.0.1:9/sim"]  # nothing answers there: a replay must not ask a fake
        try:
            lead.replay(self.folder / "journal.jsonl", out, world=inv.world(self.folder))
        finally:
            sim._at[:] = was
        a, b = lead.counts(self.store), lead.counts(out)
        self.assertEqual((a["nodes"], a["relationships"]), (b["nodes"], b["relationships"]))


def grow(data: Path, iid: str) -> list[dict]:
    """Follow everything a workspace can follow, first come first served. Returns the moves made."""
    folder, made = data / iid, []
    meta = json.loads((folder / "meta.json").read_text())
    for _ in range(30):
        todo = [e for e in lead.frontier(inv.store_of(folder, meta), world=inv.world(folder)) if e["follow"] and not e["searched"]]
        if not todo:
            return made
        made.append(inv.follow(data, "judge", iid, todo[0]["id"]))
    raise AssertionError("still growing after 30 moves")


class Disconnect(unittest.TestCase):
    """A connector disconnected takes back the moves that grew from it: the graph is as if they were never made."""

    def setUp(self) -> None:
        self.data = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.data, True)

    def start(self, *providers: str) -> tuple[str, Path, Path]:
        meta = inv.start_sim(self.data, "judge", "praxanto")
        for p in providers:
            inv.attach(self.data, "judge", meta["id"], p)
        folder = self.data / meta["id"]
        return meta["id"], folder, inv.store_of(folder, meta)

    def found(self, store: Path) -> dict:
        conn = relate.connect(str(store), read_only=True)
        try:
            q = lambda c: sorted(r["k"] for r in conn.execute(c))
            return {"repos": q("MATCH (r:Repo) RETURN r.name AS k"), "accounts": q("MATCH (a:Account) RETURN a.key AS k"),
                    "zones": q("MATCH (z:Zone) RETURN z.name AS k")}
        finally:
            conn.close()

    def test_each_connector_says_what_it_found_and_not_only_how_many_moves(self) -> None:
        iid, folder, store = self.start("github", "cloudflare", "aws", "fly", "vercel")
        self.assertEqual({c["provider"]: c["found"] for c in inv.connectors(self.data, "judge", iid)},
                         {p: "" for p in ("github", "cloudflare", "aws", "fly", "vercel")}, "nothing read yet")
        grow(self.data, iid)
        shelf = {c["provider"]: c for c in inv.connectors(self.data, "judge", iid)}
        self.assertEqual(shelf["github"]["found"], "6 repositories scanned, 2 hostnames looked up")
        self.assertEqual(shelf["cloudflare"]["found"], "1 zone, 13 DNS records")
        self.assertEqual(shelf["aws"]["found"], "1 resource in us-east-1 and 1 global, 1 Bedrock inference profile in eu-west-3")
        self.assertEqual(shelf["fly"]["found"], "5 apps on 8 machines in cdg, fra")
        self.assertEqual(shelf["vercel"]["found"], "2 projects in cdg1")
        self.assertEqual([shelf[p]["moves"] for p in ("aws", "fly", "vercel")], [1, 1, 1], "a whole account is one read")

    def test_disconnecting_undoes_what_grew_from_it(self) -> None:
        iid, folder, store = self.start("cloudflare", "github")
        grow(self.data, iid)
        shelf = {c["provider"]: c for c in inv.connectors(self.data, "judge", iid)}
        self.assertGreater(shelf["github"]["moves"], 1, "the listing, and the scans made from it")
        journal = lead.read_journal(folder / "journal.jsonl")
        listing = next(m for m in journal if m.get("move") == "list-repos")

        undone = inv.detach(self.data, "judge", iid, "github")
        self.assertEqual(undone["title"], "GitHub")
        self.assertIn(listing["id"], undone["moves"])
        self.assertEqual(len(undone["moves"]), shelf["github"]["moves"])
        left = lead.read_journal(folder / "journal.jsonl")
        self.assertFalse({m["id"] for m in lead.moves_of(left)} & set(undone["moves"]))
        self.assertFalse(any(m.get("from") in undone["moves"] for m in lead.moves_of(left)), "no move stays whose finder went")
        self.assertFalse(next(c for c in inv.connectors(self.data, "judge", iid) if c["provider"] == "github")["attached"])
        ids = [e["id"] for e in lead.frontier(store, world=inv.world(folder))]
        self.assertNotIn("owner:praxanto", ids, "its starting point leaves with it")
        self.assertEqual([p.name for p in (folder / "repos").iterdir() if not any(m.get("path", "").endswith("/" + p.name) for m in lead.moves_of(left))], [],
                         "its downloads are deleted, unless a move that stays reads them")
        self.assertEqual(inv.activity(folder, json.loads((folder / "meta.json").read_text()))[0]["text"], "Disconnected GitHub")

        # what stays, grown to the end, is what Cloudflare alone grows to
        grow(self.data, iid)
        only, ofolder, ostore = self.start("cloudflare")
        grow(self.data, only)
        self.assertEqual(self.found(store), self.found(ostore))

        # and it can be connected again, with new moves numbered past the old ones
        inv.attach(self.data, "judge", iid, "github")
        self.assertIn("owner:praxanto", [e["id"] for e in lead.frontier(store, world=inv.world(folder))])
        grow(self.data, iid)
        ids = [m["id"] for m in lead.moves_of(lead.read_journal(folder / "journal.jsonl"))]
        self.assertEqual(len(ids), len(set(ids)), "no two moves share an id")
        opened = [e["id"] for e in lead.read_journal(folder / "journal.jsonl") if e["op"] == "open"]
        self.assertEqual(len(opened), len(set(opened)), "no two questions share an id")
        both, bfolder, bstore = self.start("cloudflare", "github")
        grow(self.data, both)
        self.assertEqual(self.found(store), self.found(bstore))

    def test_a_connector_with_no_moves_is_simply_detached(self) -> None:
        iid, folder, store = self.start("aws", "vercel")
        self.assertEqual(inv.detach(self.data, "judge", iid, "vercel")["moves"], [])
        self.assertEqual([c["provider"] for c in json.loads((folder / "connectors.json").read_text())], ["aws"])
        self.assertEqual(list((folder / "reads" / "accounts").glob("vercel*")), [], "its saved read is taken back")
        with self.assertRaises(inv.Refused):
            inv.detach(self.data, "judge", iid, "vercel")
        with self.assertRaises(inv.Refused):
            inv.detach(self.data, "someone-else", iid, "aws")


if __name__ == "__main__":
    unittest.main()
