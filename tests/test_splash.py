"""The splash page's saved composite (splash.data.json), and the page baked from it.

    uv run python -m unittest tests.test_splash

Reads the saved file as it is committed; nothing is grown here (uv run python splash.py makes the file again).
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import splash  # noqa: E402

SAVED = json.loads(splash.SAVED.read_text(encoding="utf-8"))


def baked(page: bytes) -> dict:
    html = page.decode("utf-8")
    start = html.index("const DATA = ") + len("const DATA = ")
    return json.JSONDecoder().raw_decode(html, start)[0]


class Composite(unittest.TestCase):
    def test_it_says_which_parts_are_constructed_and_which_accounts_are_simulated(self):
        parts = {w["name"]: w for w in SAVED["where"]["workspaces"]["workspaces"]}
        self.assertEqual(list(parts), ["Praxanto", "Flanova", "Levelang"])
        self.assertTrue(parts["Praxanto"]["constructed"] and parts["Praxanto"]["simulated"])
        self.assertTrue(parts["Flanova"]["constructed"] and not parts["Flanova"]["simulated"])
        self.assertFalse(parts["Levelang"]["constructed"] or parts["Levelang"]["simulated"])

    def test_every_row_belongs_to_one_part(self):
        where = SAVED["where"]
        parts = where["workspaces"]["workspaces"]
        repos = [r for w in parts for r in w["repos"]]
        self.assertEqual(len(repos), len(set(repos)), "a repository is in two parts")
        self.assertEqual(sorted(repos), sorted(r["name"] for r in where["repos"]))
        self.assertLessEqual({a["repo"] for a in where["assets"]}, set(repos))
        self.assertLessEqual({h["account"] for h in where["held"]}, {a["key"] for w in parts for a in w["accounts"]})
        self.assertLessEqual({z["zone"] for z in where["zones"]}, {z for w in parts for z in w["zones"]})

    def test_the_simulated_workspace_read_every_connector(self):
        moves = SAVED["made"]["moves"]
        for account in ("account:aws:", "account:cloudflare:", "account:fly:", "account:vercel:", "owner:"):
            self.assertTrue(any(m.startswith(account) for m in moves), f"no move {account}…")
        self.assertTrue(all(h["constructed"] for h in SAVED["where"]["held"] if h["account"].split(":")[1] == "praxanto" or h["account"].startswith("aws:")))

    def test_questions_carry_no_number_of_one_store(self):
        self.assertTrue(SAVED["questions"])
        self.assertTrue(all(q["id"] is None for q in SAVED["questions"]))
        texts = [q["text"] for q in SAVED["questions"]]
        self.assertEqual(len(texts), len(set(texts)))

    def test_two_parts_with_the_same_repository_are_refused(self):
        where = {**SAVED["where"], "workspaces": SAVED["where"]["workspaces"]["workspaces"][:1]}
        with self.assertRaises(AssertionError):
            splash.compose([(where, []), (where, [])])


class Page(unittest.TestCase):
    def test_the_page_draws_the_composite_and_counts_the_served_store(self):
        served = {"repos": [{"name": "a"}, {"name": "b"}], "orgs": {"x": {}}}
        questions = [{"id": "q1", "status": "open", "text": "?"}, {"id": "q2", "status": "settled by the scan", "text": "!"}]
        data = baked(splash.page(served, questions, {"nodes": 5, "relationships": 7}, lead=True))
        self.assertEqual([w["name"] for w in data["where"]["workspaces"]["workspaces"]], ["Praxanto", "Flanova", "Levelang"])
        self.assertIn("world", data["where"])
        self.assertEqual(data["counts"], {"nodes": 5, "relationships": 7, "repos": 2, "orgs": 1, "questions": 2, "open": 1})
        self.assertEqual(len(data["questions"]), len(SAVED["questions"]))
        self.assertTrue(data["lead"])

    def test_with_nothing_saved_the_page_draws_the_served_store(self):
        served = {"repos": [], "orgs": {}, "marker": True}
        data = baked(splash.page(served, [], None, lead=False, saved=Path("/nonexistent/splash.data.json")))
        self.assertEqual(data["where"], served)
        self.assertIsNone(data["counts"])


if __name__ == "__main__":
    unittest.main()
