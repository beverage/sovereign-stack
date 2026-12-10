"""What the scan reads as a repository's own code, and what it sets aside.

    uv run python -m unittest tests.test_scan

Standard library only; a small repository is written to a temporary folder.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scan.repo import is_marked, scan_repo  # noqa: E402
from scan.seed import DEFAULT_SEED, Seed  # noqa: E402

SEED = Seed.load(DEFAULT_SEED)


def repo(files: dict[str, str]) -> Path:
    root = Path(tempfile.mkdtemp()) / "app"
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    return root


class OwnCode(unittest.TestCase):
    def test_a_fixture_is_set_aside_like_a_test(self) -> None:
        facts = scan_repo(repo({
            "app/main.py": 'URL = "https://api.mistral.ai/v1/chat"\n',
            "fixtures/example-shop/app/pay.py": 'URL = "https://api.stripe.com/v1/charges"\n',
            "testdata/aws.py": 'URL = "https://s3.amazonaws.com/x"\n'}), SEED)
        self.assertEqual({f: (v["test"]) for f, v in facts.files.items()},
                         {"app/main.py": False, "fixtures/example-shop/app/pay.py": True, "testdata/aws.py": True})

    def test_files_the_repository_marks_generated_are_not_read(self) -> None:
        facts = scan_repo(repo({
            ".gitattributes": "# saved reads\nresolve/reads/*.json linguist-generated\nthird/** linguist-vendored=true\n"
                              "*.lock -diff\nkeep.json linguist-generated=false\n",
            "resolve/lookup.py": 'LIST = "https://ip-ranges.amazonaws.com/ip-ranges.json"\n',
            "resolve/reads/a.json": '{"url": "https://ip-ranges.amazonaws.com/ip-ranges.json"}\n',
            "third/lib/x.py": 'URL = "https://api.openai.com/v1"\n',
            "keep.json": '{"url": "https://api.mistral.ai"}\n'}), SEED)
        self.assertEqual(sorted(facts.files), ["keep.json", "resolve/lookup.py"])
        self.assertEqual(sorted({h.file for h in facts.hits}), ["keep.json", "resolve/lookup.py"])

    def test_patterns_match_as_gitattributes_does(self) -> None:
        self.assertTrue(is_marked("resolve/reads/a.json", ["/resolve/reads/*.json"]))
        self.assertTrue(is_marked("deep/in/gen.pb.go", ["*.pb.go"]))
        self.assertTrue(is_marked("third/a/b.py", ["third/**"]))
        self.assertFalse(is_marked("other/resolve/reads/a.json", ["resolve/reads/*.json"]))
        self.assertFalse(is_marked("app/main.py", []))


if __name__ == "__main__":
    unittest.main()
