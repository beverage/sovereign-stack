"""A server on this machine with no Mistral key takes Anthropic's or OpenAI's from the shell, for the agent and Ask.

Standard library only. No call is made: the models are only built, and their names and keys read."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import serve  # noqa: E402
from lead import agent  # noqa: E402

CLAUDE = "sk-ant-" + "a" * 32
OPENAI = "sk-" + "b" * 32
MISTRAL = "m" * 32


class ShellModel(unittest.TestCase):
    def test_each_name_gives_its_provider(self) -> None:
        kind, make = agent.shell_model({"ANTHROPIC_API_KEY": CLAUDE})
        self.assertEqual(kind, "claude")
        self.assertIsInstance(make(), agent.Claude)
        self.assertEqual(make().name, agent.CLAUDE_VISITOR)
        kind, make = agent.shell_model({"OPENAI_API_KEY": OPENAI})
        self.assertEqual(kind, "openai")
        self.assertIsInstance(make(), agent.OpenAI)
        self.assertEqual(make().name, agent.OPENAI_MODEL)
        self.assertEqual(agent.shell_model({"CLAUDE_API_KEY": CLAUDE})[0], "claude")

    def test_none_without_a_key(self) -> None:
        self.assertEqual(agent.shell_model({}), (None, None))
        self.assertEqual(agent.shell_model({"OPENAI_API_KEY": "  "}), (None, None))

    def test_anthropic_comes_before_openai(self) -> None:
        self.assertEqual(agent.shell_model({"ANTHROPIC_API_KEY": CLAUDE, "OPENAI_API_KEY": OPENAI})[0], "claude")

    def test_another_programs_anthropic_key_is_passed_over(self) -> None:
        env = {"ANTHROPIC_API_KEY": CLAUDE, "ANTHROPIC_BASE_URL": "https://elsewhere.example"}
        self.assertEqual(agent.shell_model(env), (None, None))
        self.assertEqual(agent.shell_model({**env, "OPENAI_API_KEY": OPENAI})[0], "openai")

    def test_a_key_of_another_shape_is_not_sent(self) -> None:
        self.assertEqual(agent.shell_model({"OPENAI_API_KEY": CLAUDE}), (None, None))
        self.assertEqual(agent.shell_model({"ANTHROPIC_API_KEY": OPENAI}), (None, None))


class Setup(unittest.TestCase):
    def setup(self, env: dict, public: bool = False) -> tuple:
        with mock.patch.dict(os.environ, env, clear=True):
            return serve.agent_setup(public)[0], serve.ask_setup(public)

    def test_openai_from_the_shell_runs_the_agent_and_ask(self) -> None:
        make, askers = self.setup({"OPENAI_API_KEY": OPENAI})
        self.assertIsInstance(make(), agent.OpenAI)
        self.assertEqual(askers["default"], "openai")
        self.assertIsInstance(askers["openai"](), agent.OpenAI)

    def test_anthropic_from_the_shell_runs_the_agent_and_ask(self) -> None:
        make, askers = self.setup({"ANTHROPIC_API_KEY": CLAUDE})
        self.assertIsInstance(make(), agent.Claude)
        self.assertEqual(askers["default"], "claude")
        self.assertIsInstance(askers["claude"](), agent.Claude)

    def test_mistral_still_comes_first(self) -> None:
        make, askers = self.setup({"MISTRAL_API_KEY": MISTRAL, "ANTHROPIC_API_KEY": CLAUDE, "OPENAI_API_KEY": OPENAI})
        self.assertIsInstance(make(), agent.Mistral)
        self.assertEqual(askers["default"], "mistral")
        self.assertNotIn("openai", askers)

    def test_hosted_takes_mistral_only(self) -> None:
        make, askers = self.setup({"ANTHROPIC_API_KEY": CLAUDE, "OPENAI_API_KEY": OPENAI}, public=True)
        self.assertIsNone(make)
        self.assertIsNone(askers["default"])


if __name__ == "__main__":
    unittest.main()
