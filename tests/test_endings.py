"""Domain endings and what a zone names: the registry of a hostname's ending, a zone's mail and certificates, and
the region a hostname in one of its records carries.

    uv run python -m unittest tests.test_endings

Standard library only. The store tests read the constructed Praxanto zone into a temporary store.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import account  # noqa: E402
import lead  # noqa: E402
import map as map_page  # noqa: E402
import relate  # noqa: E402
import resolve  # noqa: E402
from account.cloudflare import caa_issuer, record  # noqa: E402
from scan.load import load_seed, open_fresh  # noqa: E402
from scan.seed import DEFAULT_SEED, Seed, ending_of  # noqa: E402

SEED = Seed.load(DEFAULT_SEED)


class Endings(unittest.TestCase):
    def test_the_ending_of_a_name_or_a_glob(self) -> None:
        self.assertEqual(ending_of("api.mistral.ai"), "ai")
        self.assertEqual(ending_of("*.scw.cloud"), "cloud")
        self.assertEqual(ending_of("Praxanto.Example."), "example")
        self.assertIsNone(ending_of("localhost"))
        self.assertIsNone(ending_of("10.0.0.1"))

    def test_a_registry_is_a_service_its_manager_runs(self) -> None:
        reg = SEED.services[".ai registry"]
        self.assertEqual((reg.kind, reg.operator, reg.operator_role), ("registry", "Government of Anguilla", "registry manager"))
        self.assertEqual(SEED.registry_of("api.mistral.ai"), ".ai registry")
        self.assertIsNone(SEED.registry_of("praxanto.example"))  # reserved: no registry

    def test_each_hosted_service_is_named_under_the_endings_of_its_hosts(self) -> None:
        under = {(h["from"], h["to"]) for h in SEED.names}
        self.assertIn(("Mistral API", ".ai registry"), under)
        self.assertIn(("Hugging Face Hub", ".co registry"), under)
        self.assertIn(("Proton Mail", ".ch registry"), under)
        self.assertTrue({("Vercel", ".app registry"), ("Vercel", ".com registry")} <= under)
        # derived hops are not seed hops: the exposure lens follows those, and a registry controls no provider
        self.assertFalse(any(h["rel"] == "NAMED_UNDER" for h in SEED.hops))
        for h in SEED.names:
            self.assertTrue(h["source"].startswith("https://www.iana.org/domains/root/db/"), h)


class CAA(unittest.TestCase):
    def test_the_issuer_is_kept_and_nothing_else(self) -> None:
        api = {"name": "x.example", "type": "CAA", "content": '0 issue "globalsign.com"', "data": {"flags": 0, "tag": "issue", "value": "globalsign.com"}}
        self.assertEqual(record(api)["issuer"], "globalsign.com")
        self.assertEqual(caa_issuer({"content": '0 issuewild "letsencrypt.org; validationmethods=dns-01"'}), "letsencrypt.org")
        self.assertIsNone(caa_issuer({"content": '0 iodef "mailto:security@x.example"'}))
        self.assertIsNone(caa_issuer({"content": '0 issue ";"'}))  # nobody may issue


class ZoneJoins(unittest.TestCase):
    def test_the_praxanto_zone_names_its_mail_and_certificates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            conn = relate.connect(str(praxanto_zone(tmp)), read_only=True)
            try:
                got = {(r["rel"], r["service"]) for r in conn.execute(
                    "MATCH (:Zone {name: 'praxanto.example'})-[r]->(s:Service) RETURN type(r) AS rel, s.name AS service")}
            finally:
                conn.close()
        self.assertEqual(got, {("RECEIVES_MAIL_AT", "Proton Mail"), ("RECEIVES_MAIL_AT", "Amazon SES"),
                               ("SENDS_MAIL_VIA", "Proton Mail"), ("SENDS_MAIL_VIA", "Mailjet"), ("SENDS_MAIL_VIA", "Amazon SES"),
                               ("CERTIFICATES_FROM", "GlobalSign"), ("CERTIFICATES_FROM", "Let's Encrypt")})


def praxanto_zone(tmp: str) -> Path:
    """The constructed Praxanto zone, read into a store of its own."""
    store, journal = Path(tmp) / "z.live", Path(tmp) / "z.jsonl"
    lead.start("host", "praxanto.example", store, journal)
    [entry] = [e for e in lead.frontier(store) if e["kind"] == "zone"]
    lead.follow(entry["id"], store)
    return store


class ZoneRegions(unittest.TestCase):
    """A hostname a zone's own record names can carry a region, as one written in code can. The same seed patterns read it."""

    def test_the_mail_from_hostname_carries_its_region(self) -> None:
        aws = SEED.clouds["aws"]
        self.assertEqual(aws.region_in_host("feedback-smtp.eu-west-1.amazonses.com"), "eu-west-1")
        self.assertEqual(aws.region_in_host("feedback-smtp.us-east-1.amazonses.com"), "us-east-1")
        self.assertIsNone(aws.region_in_host("amazonses.com"), "the name an SPF record includes: the service, and no region")
        self.assertIsNone(aws.region_in_host("feedback-smtp.somewhere.amazonses.com"), "not shaped like an AWS region")
        self.assertIsNone(aws.region_in_host("feedback-smtp.eu-west-1.amazonses.com.praxanto.example"))
        self.assertEqual(SEED.by_host("feedback-smtp.eu-west-1.amazonses.com").name, "Amazon SES")

    def test_the_praxanto_zone_puts_amazon_ses_where_its_mx_record_says(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            conn = relate.connect(str(praxanto_zone(tmp)), read_only=True)
            try:
                placed = [dict(r) for r in conn.execute(
                    "MATCH (z:Zone)-[i:NAMES_IN]->(g:Region) OPTIONAL MATCH (g)-[:AT]->(p:Place) "
                    "RETURN z.name AS zone, i.service AS service, i.rel AS rel, i.names AS names, i.basis AS basis, i.evidence AS evidence, "
                    "i.read AS read, g.key AS region, p.name AS place")]
                rows = map_page.zones_named([dict(r) for r in conn.execute(map_page.ZONE_NAMED)], [dict(r) for r in conn.execute(map_page.ZONE_PLACED)])
                coded = conn.execute("MATCH (a:Asset) RETURN count(a) AS n").fetchone()["n"]
                edges = conn.execute("MATCH (:Zone)-[r]->(:Service) RETURN count(r) AS n").fetchone()["n"]
            finally:
                conn.close()
        # one record names a region, and only that one is placed: the MX record of the MAIL FROM name
        [ses] = placed
        self.assertEqual((ses["zone"], ses["service"], ses["rel"], ses["names"], ses["region"], ses["place"]),
                         ("praxanto.example", "Amazon SES", "RECEIVES_MAIL_AT", ["feedback-smtp.eu-west-1.amazonses.com"], "aws:eu-west-1", "Ireland"))
        self.assertEqual(ses["basis"], "region written in the hostname the zone's MX record names")
        self.assertTrue(ses["evidence"].startswith("MX record in the zone praxanto.example naming feedback-smtp.eu-west-1.amazonses.com: "), ses["evidence"])
        self.assertTrue(ses["read"])
        # what the map is handed: that record under its region, every other with none, and none lost
        self.assertEqual(len(rows), edges)
        where = {(z["service"], z["rel"]): (z["code"], z["place"]) for z in rows}
        self.assertEqual(where[("Amazon SES", "RECEIVES_MAIL_AT")], ("eu-west-1", "Ireland"))
        self.assertEqual(where[("Amazon SES", "SENDS_MAIL_VIA")], (None, None), "its SPF record includes amazonses.com: no region in that")
        self.assertEqual({v for k, v in where.items() if k[0] != "Amazon SES"}, {(None, None)}, "Proton, Mailjet and the certificate issuers stay unplaced")
        self.assertEqual(coded, 0, "nothing is added to what the code says: a zone has no asset, and no IN edge")

    def test_a_region_with_no_row_in_the_seed_is_kept_without_a_place(self) -> None:
        zone = {"name": "x.example", "read": "2026-12-11", "senders": [], "issuers": [],
                "mail": ["feedback-smtp.ap-southeast-2.amazonses.com", "feedback-smtp.eu-west-1.amazonses.com", "mail.protonmail.ch"]}
        with tempfile.TemporaryDirectory() as tmp:
            conn = open_fresh(Path(tmp) / "s.rl")
            try:
                load_seed(conn, SEED)
                conn.execute("CREATE (:Zone {name: 'x.example'})")
                account._zone_names(conn, [zone], SEED, "written for this test")
                account._zone_names(conn, [zone], SEED, "written for this test")  # a second fold writes nothing twice
                rows = map_page.zones_named([dict(r) for r in conn.execute(map_page.ZONE_NAMED)], [dict(r) for r in conn.execute(map_page.ZONE_PLACED)])
            finally:
                conn.close()
        self.assertEqual(sorted((z["service"], z["code"], z["place"], z["names"]) for z in rows if z["code"]),
                         [("Amazon SES", "ap-southeast-2", None, ["feedback-smtp.ap-southeast-2.amazonses.com"]),
                          ("Amazon SES", "eu-west-1", "Ireland", ["feedback-smtp.eu-west-1.amazonses.com"])])
        self.assertEqual([(z["service"], z["names"]) for z in rows if not z["code"]], [("Proton Mail", ["mail.protonmail.ch"])])

    def test_names_that_carry_no_region_stay_on_the_shelf(self) -> None:
        named = [{"zone": "x.example", "rel": "RECEIVES_MAIL_AT", "service": "Amazon SES", "read": "2026-12-11", "evidence": "MX records in the zone",
                  "names": ["feedback-smtp.eu-west-1.amazonses.com", "inbound.amazonses.com"]},
                 {"zone": "x.example", "rel": "SENDS_MAIL_VIA", "service": "Amazon SES", "read": "2026-12-11", "evidence": "SPF include in the zone",
                  "names": ["amazonses.com"]}]
        placed = [{"zone": "x.example", "rel": "RECEIVES_MAIL_AT", "service": "Amazon SES", "read": "2026-12-11", "evidence": "MX record in the zone",
                   "names": ["feedback-smtp.eu-west-1.amazonses.com"], "basis": "region written in the hostname the zone's MX record names",
                   "cloud": "aws", "code": "eu-west-1", "label": "Europe (Ireland)", "region_source": "https://docs.aws.amazon.com/", "place": "Ireland"}]
        rows = map_page.zones_named(named, placed)
        self.assertEqual([(z["rel"], z["code"], z["names"]) for z in rows],
                         [("RECEIVES_MAIL_AT", "eu-west-1", ["feedback-smtp.eu-west-1.amazonses.com"]),
                          ("RECEIVES_MAIL_AT", None, ["inbound.amazonses.com"]),
                          ("SENDS_MAIL_VIA", None, ["amazonses.com"])])
        self.assertEqual(map_page.zones_named(named, []), [{**z, "basis": None, "cloud": None, "code": None, "label": None, "region_source": None, "place": None}
                                                            for z in named], "a store written before this rule draws as it did")

    def test_what_a_resolver_answers_with_the_same_name_stays_dns_evidence(self) -> None:
        # The zone's record is what its owner wrote, read from the account. The same hostname met in a public DNS answer
        # (a CNAME chain) is one asker's answer on one day: it is shown as DNS evidence and places nothing.
        snap = {"host": "bounce.x.example", "read": "2026-12-11", "by": "public DNS over HTTPS", "status": "answered", "addresses": [], "lists": {},
                "chain": ["bounce.x.example", "feedback-smtp.eu-west-1.amazonses.com"]}
        [region] = [s for s in resolve.shows(snap, SEED) if s["kind"] == "region"]
        self.assertEqual((region["region"], region["list"]), ("aws:eu-west-1", "alias"))
        self.assertIn("the code does not state it", region["text"])


if __name__ == "__main__":
    unittest.main()
