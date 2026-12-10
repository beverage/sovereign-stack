"""Domain endings and what a zone names: the registry of a hostname's ending, and a zone's mail and certificates.

    uv run python -m unittest tests.test_endings

Standard library only. The store test reads the constructed Praxanto zone into a temporary store.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import lead  # noqa: E402
import relate  # noqa: E402
from account.cloudflare import caa_issuer, record  # noqa: E402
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
            store, journal = Path(tmp) / "z.live", Path(tmp) / "z.jsonl"
            lead.start("host", "praxanto.example", store, journal)
            [entry] = [e for e in lead.frontier(store) if e["kind"] == "zone"]
            lead.follow(entry["id"], store)
            conn = relate.connect(str(store), read_only=True)
            try:
                got = {(r["rel"], r["service"]) for r in conn.execute(
                    "MATCH (:Zone {name: 'praxanto.example'})-[r]->(s:Service) RETURN type(r) AS rel, s.name AS service")}
            finally:
                conn.close()
        self.assertEqual(got, {("RECEIVES_MAIL_AT", "Proton Mail"), ("RECEIVES_MAIL_AT", "Amazon SES"),
                               ("SENDS_MAIL_VIA", "Proton Mail"), ("SENDS_MAIL_VIA", "Mailjet"), ("SENDS_MAIL_VIA", "Amazon SES"),
                               ("CERTIFICATES_FROM", "GlobalSign"), ("CERTIFICATES_FROM", "Let's Encrypt")})


if __name__ == "__main__":
    unittest.main()
