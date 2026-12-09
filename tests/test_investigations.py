"""Investigations stay in their own World, and grow the same graph a recorded run did.

    uv run python -m unittest tests.test_investigations

Standard library only. Each test works in a temporary folder and leaves nothing behind.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import investigations  # noqa: E402
import lead  # noqa: E402

RECORDED = lead.ROOT / "runs" / "praxanto-domain.jsonl"


class InvestigationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)
        self.meta = investigations.start_demo(self.data, "local", "praxanto")
        self.folder = self.data / self.meta["id"]
        self.world = investigations.world(self.folder)
        self.store = investigations.store_of(self.folder, self.meta)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_never_reaches_the_owners_reads_or_cloned_repositories(self) -> None:
        self.assertFalse(any("demo-repos" in p for p in self.world.repos), self.world.repos)
        for repo in lead.on_disk(self.world).values():
            self.assertTrue(repo.resolve().is_relative_to(lead.ROOT / "fixtures") or repo.resolve().is_relative_to(self.folder.resolve()), repo)
        for read in lead.saved_reads(self.world):
            self.assertNotIn("account/snapshots", read["path"])
        self.assertNotIn(lead.SNAPSHOTS, self.world.accounts)

    def test_belongs_to_its_owner_only(self) -> None:
        self.assertIsNotNone(investigations.get(self.data, "local", self.meta["id"]))
        self.assertIsNone(investigations.get(self.data, "someone else", self.meta["id"]))
        self.assertEqual(investigations.listing(self.data, "someone else"), [])
        self.assertIsNone(investigations.get(self.data, "local", "../" + self.meta["id"]))
        self.assertFalse(investigations.remove(self.data, "someone else", self.meta["id"]))

    def test_the_recorded_moves_grow_the_recorded_graph(self) -> None:
        """Following, one by one, the moves runs/praxanto-domain.jsonl made gives the store its replay gives."""
        for move in (e for e in lead.read_journal(RECORDED) if e["op"] == "move"):
            lead.follow(move["frontier"], self.store, world=self.world)
        grown = lead.counts(self.store)
        replayed = lead.replay(RECORDED, self.folder / "replay.live", world=self.world)["counts"]
        for key in ("nodes", "relationships", "repos", "questions"):
            self.assertEqual(grown[key], replayed[key], key)
        self.assertEqual(len(grown["repos"]), 6)

    def test_a_limit_refuses_one_more(self) -> None:
        with self.assertRaises(investigations.Refused):
            investigations.start_demo(self.data, "local", "praxanto", limit=1)
        with self.assertRaises(investigations.Refused):
            investigations.start_demo(self.data, "local", "no such demo")


if __name__ == "__main__":
    unittest.main()
