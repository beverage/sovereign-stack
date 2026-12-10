"""Ask, with stand-ins for the model: no key and no network.

    uv run python -m unittest tests.test_ask

Standard library only. The facts are a small copy of what blast.build returns; a fake Anthropic server checks the
Messages API wire format the docs give, as tests/test_agent.py does for Mistral.
"""
from __future__ import annotations

import http.client
import json
import socket
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ask  # noqa: E402
import lead  # noqa: E402
import serve  # noqa: E402
from lead import agent  # noqa: E402
from tests.test_agent import Script, call, words  # noqa: E402

FACTS = {
    "repos": ["booking", "billing", "game"],
    "workspaces": {"workspaces": [
        {"key": "clinic", "name": "Clinic", "label": "Clinic (constructed example)", "repos": ["booking", "billing"]},
        {"key": "fun", "name": "Fun", "label": "Fun", "repos": ["game"]}]},
    "orgs": {"Amazon": {}, "Microsoft": {}, "Supabase, Inc.": {}, "Hetzner": {}},
    "services": {"AWS": {"operators": ["Amazon"]}, "Supabase": {"operators": ["Supabase, Inc."]}, "Azure": {"operators": ["Microsoft"]}},
    "answers": {
        "Amazon": {"rows": [{"repo": "booking", "chain": ["Supabase", "AWS"]}], "deploys": [], "fronts": [], "regions": []},
        "Supabase, Inc.": {"rows": [{"repo": "booking", "chain": ["Supabase"]}, {"repo": "billing", "chain": ["Supabase"]}]},
        "Microsoft": {"rows": [{"repo": "game", "chain": ["Azure"]}]},
    },
}
HERE = {"view": "breaks", "ws": "clinic", "repo": "booking", "org": "Supabase, Inc.", "lens": "controls"}


class Facts(unittest.TestCase):
    def test_the_scope_is_checked_and_said(self) -> None:
        scope = ask.Scope(FACTS, {**HERE, "repo": "nope", "ws": "clinic"}, "Supabase")
        self.assertEqual((scope.ws, scope.repo), ("clinic", ""))
        self.assertIn("workspace Clinic (constructed example) (ws=clinic)", scope.words())
        self.assertIn("Open in the panel: Supabase.", scope.words())
        self.assertIn("project 'nope'", scope.words())

    def test_reaches_is_narrowed_to_the_scope(self) -> None:
        scope = ask.Scope(FACTS, HERE)
        amazon = ask.reaches(scope, "aws")  # a service's name means its operator
        self.assertEqual((amazon["organisation"], amazon["reached_here"], amazon["through"]), ("Amazon", True, ["Supabase"]))
        microsoft = ask.reaches(scope, "Microsoft")
        self.assertEqual((microsoft["reached_here"], microsoft["other_workspaces_that_reach_it"]), (False, ["Fun"]))
        self.assertIn("Amazon", ask.reaches(scope, "Amazn")["closest"])
        self.assertEqual([o["organisation"] for o in ask.organisations(scope)["organisations"]], ["Amazon", "Supabase, Inc."])

    def test_show_names_only_what_the_graph_holds_in_scope(self) -> None:
        scope = ask.Scope(FACTS, HERE)
        self.assertEqual(ask.check(scope, {"org": "amazon", "lens": "runs"}), ({"org": "Amazon", "lens": "runs"}, []))
        ok, refused = ask.check(scope, {"org": "Microsoft"})
        self.assertEqual(ok, {})
        self.assertIn("no scanned code in booking reaches Microsoft", refused[0])
        self.assertEqual(ask.check(scope, {"org": "Microsoft", "ws": "", "repo": ""})[0], {"org": "Microsoft", "ws": "", "repo": ""})
        self.assertIn("not in the workspace clinic", ask.check(scope, {"repo": "game"})[1][0])
        self.assertIn("is not in the graph", ask.check(scope, {"org": "Oracle"})[1][0])
        self.assertEqual(ask.check(scope, {"view": "sideways"})[1], ["view 'sideways': it is breaks or where"])
        self.assertEqual(ask.check(scope, {"ws": "fun"})[0], {"ws": "fun", "repo": ""})  # the project on screen is not in it

    def test_nothing_widens_unless_the_reader_presses_it(self) -> None:
        scope = ask.Scope(FACTS, HERE)
        self.assertEqual(ask.offer(scope, "Microsoft", None),
                         {"label": "Show for every workspace", "patch": {"view": "breaks", "org": "Microsoft", "ws": "", "repo": ""}})
        billing = ask.Scope(FACTS, {**HERE, "repo": "billing"})
        self.assertEqual(ask.offer(billing, "Amazon", None)["patch"], {"view": "breaks", "org": "Amazon", "repo": ""})
        self.assertIsNone(ask.offer(scope, "Amazon", None))


class Turn(unittest.TestCase):
    def test_a_refused_name_is_sent_back_and_the_second_show_is_kept(self) -> None:
        model = Script(call("show", {"org": "Amazn"}), call("show", {"org": "Amazon"}, 2), words("This is what reaches Amazon."))
        done = ask.answer(model, FACTS, "what if amazon goes dark", HERE, history=[{"q": "hello", "a": "hi"}])
        self.assertEqual((done["text"], done["patch"], done["offer"]), ("This is what reaches Amazon.", {"org": "Amazon"}, None))
        told = json.loads(model.seen[1][-1]["content"])
        self.assertIn("Amazon", told["refused"][0])
        first = model.seen[0]
        self.assertIn("On screen now: What breaks · organisation Supabase, Inc.", first[0]["content"])
        self.assertEqual([m["role"] for m in first[1:]], ["user", "assistant", "user"])

    def test_nothing_in_scope_is_an_answer_with_a_way_to_widen(self) -> None:
        model = Script(call("reaches", {"organisation": "Microsoft"}), words("Nothing scanned so far in booking reaches Microsoft."))
        done = ask.answer(model, FACTS, "what if microsoft goes dark", HERE)
        self.assertIsNone(done["patch"])
        self.assertEqual(done["offer"]["label"], "Show for every workspace")

    def test_the_words_obey_the_rules_code_can_check(self) -> None:
        done = ask.answer(Script(call("show", {"org": "Amazon"}), words("Your **sovereign** stack is safe.")), FACTS, "is it ok", HERE)
        self.assertEqual(done["text"], "The view shows the answer.")
        done = ask.answer(Script(words("It means **who owns** the `company`.")), FACTS, "what is controlled by", HERE)
        self.assertEqual((done["text"], done["patch"]), ("It means who owns the company.", None))

    def test_the_calls_are_capped(self) -> None:
        model = Script(*[call("organisations", {}, n) for n in range(1, 10)])
        done = ask.answer(model, FACTS, "loop", HERE)
        self.assertEqual(len(model.seen), ask.CALLS)
        self.assertEqual(done["text"], "There is no answer to show for that here.")


class FakeAnthropic(BaseHTTPRequestHandler):
    seen: list = []

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeAnthropic.seen.append({"key": self.headers.get("x-api-key"), "version": self.headers.get("anthropic-version"), "body": body})
        if len(FakeAnthropic.seen) == 1:
            out = {"content": [{"type": "thinking", "thinking": "", "signature": "sig"},
                               {"type": "tool_use", "id": "toolu_1", "name": "show", "input": {"org": "Amazon"}}],
                   "stop_reason": "tool_use", "usage": {"input_tokens": 50, "output_tokens": 10}}
        else:
            out = {"content": [{"type": "text", "text": "This is what reaches Amazon."}], "stop_reason": "end_turn",
                   "usage": {"input_tokens": 70, "output_tokens": 8}}
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args) -> None:
        pass


class ClaudeWire(unittest.TestCase):
    def test_tool_use_and_thinking_go_back_as_they_came(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeAnthropic)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        FakeAnthropic.seen = []
        model = agent.Claude("test-key-456", url=f"http://127.0.0.1:{server.server_port}/v1/messages")
        done = ask.answer(model, FACTS, "what if amazon goes dark", HERE)
        self.assertEqual((done["text"], done["patch"], done["by"], done["tokens"]),
                         ("This is what reaches Amazon.", {"org": "Amazon"}, "Claude · claude-opus-5-5", 138))
        first, second = FakeAnthropic.seen
        self.assertEqual((first["key"], first["version"]), ("test-key-456", "2023-06-01"))
        self.assertIn("On screen now", first["body"]["system"])
        self.assertEqual([t["name"] for t in first["body"]["tools"]], ["organisations", "reaches", "show"])
        self.assertIn("input_schema", first["body"]["tools"][0])
        said, told = second["body"]["messages"][-2], second["body"]["messages"][-1]
        self.assertEqual(said["content"][0], {"type": "thinking", "thinking": "", "signature": "sig"})
        self.assertEqual((told["role"], told["content"][0]["type"], told["content"][0]["tool_use_id"]), ("user", "tool_result", "toolu_1"))

    def test_the_results_of_one_turn_go_back_in_one_message(self) -> None:
        system, sent = agent.Claude.translate([
            {"role": "system", "content": "s"}, {"role": "user", "content": "q"},
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": "a", "function": {"name": "x", "arguments": "{}"}}, {"id": "b", "function": {"name": "y", "arguments": "{\"k\": 1}"}}]},
            {"role": "tool", "tool_call_id": "a", "content": "1"}, {"role": "tool", "tool_call_id": "b", "content": "2"}])
        self.assertEqual(system, "s")
        self.assertEqual([m["role"] for m in sent], ["user", "assistant", "user"])
        self.assertEqual(sent[1]["content"][1], {"type": "tool_use", "id": "b", "name": "y", "input": {"k": 1}})
        self.assertEqual([b["tool_use_id"] for b in sent[2]["content"]], ["a", "b"])

    def test_the_setting_chooses_the_model_and_names_the_missing_key(self) -> None:
        make, why = agent.model_from({"ASK_MODEL": "claude", "CLAUDE_API_KEY": "k", "ANTHROPIC_API_KEY": "not this"})
        self.assertIsInstance(make(), agent.Claude)
        self.assertIsNone(why)
        self.assertIn("CLAUDE_API_KEY", agent.model_from({"ASK_MODEL": "claude", "ANTHROPIC_API_KEY": "not this"})[1])
        self.assertIsInstance(agent.model_from({"MISTRAL_API_KEY": "k"})[0](), agent.Mistral)


class Failing:
    name = "failing"

    def chat(self, messages, tools):
        raise lead.Refused("Mistral did not answer: timed out")


class OverHTTP(unittest.TestCase):
    def serve(self, askers: dict) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        handler = serve.handler(self.data / "no-store.rl", self.port, data=self.data, askers=askers)
        self.server = ThreadingHTTPServer(("127.0.0.1", self.port), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        conn.request("POST", "/i", body="demo=praxanto", headers={"Origin": f"http://127.0.0.1:{self.port}",
                                                                  "Content-Type": "application/x-www-form-urlencoded"})
        self.page = conn.getresponse().getheader("Location")
        conn.close()

    def post(self, body, origin: str | None = None) -> tuple[int, dict]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        conn.request("POST", self.page + "ask", body=data, headers={"Origin": origin or f"http://127.0.0.1:{self.port}",
                                                                    "Content-Type": "application/json"})
        res = conn.getresponse()
        out = (res.status, json.loads(res.read()))
        conn.close()
        return out

    def test_a_question_is_answered_and_says_who_answered(self) -> None:
        self.serve({"mistral": lambda: Script(words("The graph is empty so far.")), "claude": None, "default": "mistral"})
        status, body = self.post({"question": "what breaks?", "link": "#view=breaks&ws=nowhere", "history": [{"q": "a", "a": "b"}]})
        self.assertEqual(status, 200, body)
        self.assertEqual((body["text"], body["patch"], body["by"]), ("The graph is empty so far.", None, "Stand-in · script"))
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        conn.request("GET", self.page)
        self.assertIn(b'<meta name="ask" content="Mistral">', conn.getresponse().read())
        conn.close()

    def test_a_model_that_does_not_answer_is_said_with_the_other(self) -> None:
        self.serve({"mistral": Failing, "claude": lambda: Script(words("Claude here.")), "default": "mistral"})
        status, body = self.post({"question": "what breaks?", "link": ""})
        self.assertEqual((status, body["retry_with"]), (502, "claude"))
        self.assertIn("did not answer", body["failed"])
        status, body = self.post({"question": "what breaks?", "link": "", "model": "claude"})
        self.assertEqual((status, body["text"]), (200, "Claude here."))

    def test_only_this_servers_pages_and_only_json(self) -> None:
        self.serve({"mistral": lambda: Script(words("x")), "claude": None, "default": "mistral"})
        self.assertEqual(self.post({"question": "q"}, origin="https://elsewhere.example")[0], 403)
        self.assertEqual(self.post(b"question=q")[0], 400)
        self.assertEqual(self.post({"question": "   "})[0], 400)
        self.assertEqual(self.post({"question": "q", "model": "claude"}), (409, {"refused": "Claude is not offered on this server.", "retry_with": "mistral"}))

    def test_off_without_a_key(self) -> None:
        self.serve({"mistral": None, "claude": None, "default": None})
        self.assertEqual(self.post({"question": "q"})[0], 409)
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        conn.request("GET", self.page)
        self.assertNotIn(b'<meta name="ask"', conn.getresponse().read())
        conn.close()


if __name__ == "__main__":
    unittest.main()
