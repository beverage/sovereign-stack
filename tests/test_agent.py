"""The agent's loop, with stand-ins for the model: no key and no network.

    uv run python -m unittest tests.test_agent

Standard library only. A fake Mistral server, run here, checks the wire format the docs give (as read on
9 December 2026); the first run against the real API is still the test that counts (plan A4).
"""
from __future__ import annotations

import contextlib
import http.client
import io
import json
import socket
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import investigations  # noqa: E402
import lead  # noqa: E402
import serve  # noqa: E402
from lead import agent  # noqa: E402

RECORDED = lead.ROOT / "runs" / "praxanto-domain.jsonl"


def call(name: str, args: dict, n: int = 1) -> dict:
    return {"message": {"role": "assistant", "content": "", "tool_calls": [
        {"id": f"c{n}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}, "usage": {"total_tokens": 100}}


def words(text: str) -> dict:
    return {"message": {"role": "assistant", "content": text}, "usage": {"total_tokens": 10}}


class Script:
    """A stand-in that says what it is given, in order; then stops."""

    def __init__(self, *replies) -> None:
        self.replies, self.name, self.seen = list(replies), "script", []

    def chat(self, messages, tools):
        self.seen.append(json.loads(json.dumps(messages)))
        return self.replies.pop(0) if self.replies else words("done")


class FirstOnFrontier:
    """A stand-in that reads the frontier, then follows its first entry, again and again."""

    name = "first on the frontier"

    def __init__(self, store: Path, world) -> None:
        self.store, self.world, self.n = store, world, 0

    def chat(self, messages, tools):
        self.n += 1
        if self.n % 2:
            return call("frontier", {}, self.n)
        first = agent.frontier_for_model(self.store, self.world)["moves"][0]["id"]
        return call("follow", {"entry_id": first, "reason": "it is ranked first"}, self.n)


class Investigation(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)
        self.meta = investigations.start_demo(self.data, "local", "praxanto")
        self.folder = self.data / self.meta["id"]
        self.world = investigations.world(self.folder)
        self.store = investigations.store_of(self.folder, self.meta)

    def tearDown(self) -> None:
        self.tmp.cleanup()


class Loop(Investigation):
    def test_the_recorded_stand_in_grows_the_recorded_graph_and_the_journal_says_who_chose(self) -> None:
        done = agent.run(self.store, agent.Recorded(RECORDED), self.world)
        self.assertEqual(done["moves"], 11)
        self.assertEqual(done["ended"], "nothing is left on the frontier to follow")
        replayed = lead.replay(RECORDED, self.data / "replay.live", world=self.world)["counts"]
        grown = lead.counts(self.store)
        for key in ("nodes", "relationships", "repos"):
            self.assertEqual(grown[key], replayed[key], key)
        moves = [e for e in lead.read_journal(self.folder / "journal.jsonl") if e["op"] == "move"]
        self.assertTrue(all(m["chosen_by"]["by"] == "agent" and "stand-in" in m["chosen_by"]["model"] and m["chosen_by"]["reason"] for m in moves))

    def test_what_a_misbehaving_model_gets(self) -> None:
        old, agent.SECONDS = agent.SECONDS, 0.3
        try:
            model = Script(call("follow", {"entry_id": "repo:not-on-the-frontier", "reason": "x"}),
                           call("read_cypher", {"statement": "CREATE (:Planted)"}),
                           call("read_cypher", {"statement": "MATCH (a), (b), (c), (d) RETURN count(*) AS n"}),
                           call("read_cypher", {"statement": "CALL db.labels()"}),
                           call("shell", {"command": "ls"}),
                           {"message": {"role": "assistant", "tool_calls": [{"id": "bad", "type": "function",
                                        "function": {"name": "follow", "arguments": "{not json"}}]}, "usage": {}},
                           call("follow", {"entry_id": "zone:praxanto.example", "reason": "the lead names it"}),
                           words("I stop here."))
            done = agent.run(self.store, model, self.world)
        finally:
            agent.SECONDS = old
        self.assertEqual(done["moves"], 1)
        self.assertEqual(done["ended"], "I stop here.")
        refused = [t.get("refused") for t in done["turns"]]
        self.assertIn("not on the frontier", refused[0])
        self.assertTrue(all(refused[i] is None for i in (1, 2, 3)))  # the cypher refusals are in what the model was told
        told = [json.loads(m["content"]) for m in model.seen[-1] if m["role"] == "tool"]
        self.assertIn("WriteOnReadOnly", told[1]["refused"])
        self.assertIn("timed out", told[2]["refused"])
        self.assertIn("not allowed", told[3]["refused"])
        self.assertIn("no tool 'shell'", told[4]["refused"])
        self.assertIn("not on the frontier", told[5]["refused"])  # unreadable arguments: an empty id, refused
        self.assertEqual(lead.counts(self.store)["labels"].get("Planted", 0), 0)

    def test_the_budget_and_the_call_limit_end_a_run(self) -> None:
        done = agent.run(self.store, FirstOnFrontier(self.store, self.world), self.world, budget=2)
        self.assertEqual((done["moves"], done["ended"]), (2, "the budget of 2 moves is spent"))
        looks = Script(*[call("frontier", {}, n) for n in range(10)])
        done = agent.run(self.store, looks, self.world, budget=2)
        self.assertEqual((done["moves"], done["ended"]), (0, "the limit of 6 model calls was reached"))

    def test_stop_is_asked_before_each_call(self) -> None:
        done = agent.run(self.store, FirstOnFrontier(self.store, self.world), self.world, stop=lambda: True)
        self.assertEqual((done["moves"], done["ended"]), (0, "stopped by the person watching"))


class FakeMistral(BaseHTTPRequestHandler):
    """Answers as the docs say Mistral does: one tool call with its arguments as a JSON string, then words."""

    seen: list = []
    status = 200
    stall = 0  # how many calls to leave without an answer for a second
    no_tier = False  # an account without the priority tier: a call that asks for a service tier is answered 400
    error = None  # the body of an error answer, when it should be the provider's own and not a bare "no"

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeMistral.seen.append({"auth": self.headers.get("Authorization"), "body": body})
        if FakeMistral.stall > 0:
            FakeMistral.stall -= 1
            time.sleep(1.0)
            return
        if FakeMistral.no_tier and "service_tier" in body:
            out, code = {"error": {"message": "This account cannot use that service tier."}}, 400
        elif FakeMistral.status != 200:
            out, code = FakeMistral.error or {"object": "error", "message": "no"}, FakeMistral.status
        elif self.path.endswith("/responses") and len(FakeMistral.seen) == 1:  # as the docs say OpenAI's Responses API does
            out, code = {"id": "resp_x", "object": "response", "status": "completed", "service_tier": "priority", "output": [
                {"type": "reasoning", "id": "rs_1", "summary": []},
                {"type": "function_call", "id": "fc_1", "call_id": "call_D681PevKs", "name": "follow", "status": "completed",
                 "arguments": json.dumps({"entry_id": "zone:praxanto.example", "reason": "The lead names this zone."})}],
                "usage": {"input_tokens": 900, "output_tokens": 40, "total_tokens": 940}}, 200
        elif self.path.endswith("/responses"):
            out, code = {"id": "resp_y", "object": "response", "status": "completed", "service_tier": "default", "output": [
                {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Enough for a test."}]}],
                "usage": {"input_tokens": 960, "output_tokens": 40}}, 200
        elif len(FakeMistral.seen) == 1:
            out, code = {"id": "x", "object": "chat.completion", "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
                "role": "assistant", "content": "", "tool_calls": [{"id": "D681PevKs", "type": "function", "index": 0, "function": {
                    "name": "follow", "arguments": json.dumps({"entry_id": "zone:praxanto.example", "reason": "The lead names this zone."})}}]}}],
                "usage": {"prompt_tokens": 900, "completion_tokens": 40, "total_tokens": 940}}, 200
        else:
            out, code = {"id": "y", "object": "chat.completion", "choices": [{"index": 0, "finish_reason": "stop", "message": {
                "role": "assistant", "content": "Enough for a test."}}], "usage": {"total_tokens": 1000}}, 200
        data = json.dumps(out).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args) -> None:
        pass


class Wire(Investigation):
    def setUp(self) -> None:
        super().setUp()
        FakeMistral.seen, FakeMistral.status, FakeMistral.stall, FakeMistral.no_tier, FakeMistral.error = [], 200, 0, False, None
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeMistral)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1/chat/completions"
        self.responses = f"http://127.0.0.1:{self.server.server_address[1]}/v1/responses"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        super().tearDown()

    def test_the_request_and_the_tool_result_have_the_documented_shape(self) -> None:
        done = agent.run(self.store, agent.Mistral("test-key-123", url=self.url), self.world)
        self.assertEqual((done["moves"], done["tokens"], done["ended"]), (1, 1940, "Enough for a test."))
        first, second = FakeMistral.seen
        self.assertEqual(first["auth"], "Bearer test-key-123")
        self.assertEqual(first["body"]["model"], agent.MODEL)
        self.assertEqual([t["function"]["name"] for t in first["body"]["tools"]], ["frontier", "follow", "trail", "read_cypher"])
        self.assertEqual((first["body"]["tool_choice"], first["body"]["parallel_tool_calls"]), ("auto", False))
        said, told = second["body"]["messages"][-2], second["body"]["messages"][-1]
        self.assertEqual(said["tool_calls"][0]["id"], "D681PevKs")
        self.assertEqual((told["role"], told["tool_call_id"], told["name"]), ("tool", "D681PevKs", "follow"))
        self.assertEqual(json.loads(told["content"])["made"], "m1")
        journal = (self.folder / "journal.jsonl").read_text()
        self.assertIn('"model": "mistral-medium-latest"', journal)
        self.assertNotIn("test-key-123", journal)

    def test_a_refused_key_or_a_rate_limit_ends_the_run_in_words(self) -> None:
        for status, words_ in ((401, "refused the key"), (429, "rate limit")):
            FakeMistral.seen, FakeMistral.status = [], status
            done = agent.run(self.store, agent.Mistral("test-key-123", url=self.url), self.world)
            self.assertIn(words_, done["ended"])
            self.assertNotIn("test-key-123", done["ended"])
            self.assertEqual(done["moves"], 0)


    def test_a_visitors_refused_key_is_marked_so_the_page_offers_another(self) -> None:
        FakeMistral.status = 401
        done = agent.run(self.store, agent.Mistral("test-key-123", url=self.url, theirs=True), self.world)
        self.assertTrue(done["key_refused"])
        self.assertIn("refused your key", done["ended"])
        FakeMistral.seen = []
        self.assertFalse(agent.run(self.store, agent.Mistral("test-key-123", url=self.url), self.world)["key_refused"])

    def test_a_call_that_stalls_is_sent_again_once_then_said_in_words(self) -> None:
        model = agent.Mistral("test-key-123", url=self.url, timeout=0.3)
        FakeMistral.stall = 1
        self.assertEqual(model.chat([{"role": "user", "content": "Which zone?"}], [])["message"]["content"], "Enough for a test.")
        self.assertEqual(len(FakeMistral.seen), 2)
        FakeMistral.seen, FakeMistral.stall = [], 2
        with self.assertRaises(agent.Refused) as said:
            model.chat([{"role": "user", "content": "Which zone?"}], [])
        self.assertIn("twice, within 0 seconds", str(said.exception))
        self.assertEqual(len(FakeMistral.seen), 2)

    def test_openai_is_asked_in_its_own_words(self) -> None:
        model = agent.OpenAI("sk-test-key-123", url=self.responses)
        done = agent.run(self.store, model, self.world)
        self.assertEqual((done["moves"], done["tokens"], done["ended"]), (1, 1940, "Enough for a test."))  # 940, then 960 + 40
        first, second = FakeMistral.seen
        self.assertEqual(first["auth"], "Bearer sk-test-key-123")
        body = first["body"]
        self.assertEqual((body["model"], body["reasoning"], body["store"]), (agent.OPENAI_MODEL, {"effort": "low"}, False))
        self.assertEqual(body["service_tier"], "priority")  # the faster tier, unless the shell says otherwise
        self.assertFalse({"messages", "max_tokens", "temperature", "tool_choice"} & set(body))  # chat completions' words, not this API's
        self.assertEqual([i.get("role") for i in body["input"]], ["developer", "user"])  # the system prompt is the developer's
        self.assertEqual([t["name"] for t in body["tools"]], ["frontier", "follow", "trail", "read_cypher"])
        self.assertEqual({(t["type"], t["strict"]) for t in body["tools"]}, {("function", False)})  # strict would fill every parameter
        self.assertFalse(body["parallel_tool_calls"])
        said, told = second["body"]["input"][-2], second["body"]["input"][-1]  # the call and its result, joined by the call's id
        self.assertEqual((said["type"], said["call_id"], said["name"]), ("function_call", "call_D681PevKs", "follow"))
        self.assertEqual((told["type"], told["call_id"]), ("function_call_output", "call_D681PevKs"))
        self.assertEqual(json.loads(told["output"])["made"], "m1")
        self.assertEqual(model.served, "default")  # the tier OpenAI says answered the last call
        journal = (self.folder / "journal.jsonl").read_text()
        self.assertIn(f'"model": "{agent.OPENAI_MODEL}"', journal)
        self.assertNotIn("sk-test-key-123", journal)
        FakeMistral.seen = []  # with no tools, none are named
        agent.OpenAI("sk-test-key-123", url=self.responses).chat([{"role": "user", "content": "Which zone?"}], [])
        self.assertFalse({"tools", "parallel_tool_calls"} & set(FakeMistral.seen[0]["body"]))

    def test_openai_without_the_priority_tier_is_asked_again_on_the_standard_one(self) -> None:
        FakeMistral.no_tier = True
        model, asked = agent.OpenAI("sk-test-key-123", url=self.responses), [{"role": "user", "content": "Which zone?"}]
        FakeMistral.seen = [{}]  # as if a move had been made already: the fake answers in words
        self.assertEqual(model.chat(asked, [])["message"]["content"], "Enough for a test.")  # answered, on the second asking
        self.assertEqual(model.chat(asked, [])["message"]["content"], "Enough for a test.")
        self.assertEqual(["service_tier" in s["body"] for s in FakeMistral.seen[1:]], [True, False, False])  # asked once, then not again
        self.assertIsNone(model.tier)
        FakeMistral.seen, FakeMistral.status, FakeMistral.no_tier = [], 401, False  # a refused key is said as one, and not asked again
        with self.assertRaises(agent.KeyRefused):
            agent.OpenAI("sk-test-key-123", url=self.responses).chat(asked, [])
        self.assertEqual(len(FakeMistral.seen), 1)
        FakeMistral.status = 200
        FakeMistral.seen = []
        agent.OpenAI("sk-test-key-123", url=self.responses, tier=None).chat([{"role": "user", "content": "Which zone?"}], [])
        self.assertNotIn("service_tier", FakeMistral.seen[0]["body"])

    def test_a_refused_openai_or_anthropic_key_is_marked_so_the_page_offers_another(self) -> None:
        FakeMistral.status = 401
        for model, whose in ((agent.OpenAI("sk-test-key-123", url=self.responses), "OpenAI"),
                             (agent.Claude("sk-ant-test-key-123", url=self.url, theirs=True), "Anthropic")):
            done = agent.run(self.store, model, self.world)
            self.assertTrue(done["key_refused"], whose)
            self.assertEqual(done["ended"], f"{whose} refused your key (401): paste another, or forget it")
            self.assertEqual(done["moves"], 0)
        ours = agent.run(self.store, agent.Claude("sk-ant-test-key-123", url=self.url), self.world)  # a key of this server's
        self.assertFalse(ours["key_refused"])
        self.assertIn("check CLAUDE_API_KEY", ours["ended"])
        # OpenAI's reason is told, and no part of the key it quotes
        FakeMistral.error = {"error": {"message": "Incorrect API key provided: sk-proj-****wxyz. You can find your API key at "
                                                  "https://platform.openai.com/account/api-keys.", "type": "invalid_request_error"}}
        said = agent.run(self.store, agent.OpenAI("sk-proj-test-key-wxyz", url=self.responses), self.world)["ended"]
        self.assertEqual(said, "OpenAI refused your key (401), saying \u201cIncorrect API key provided: your key\u201d: paste another, or forget it")
        FakeMistral.error = {"error": {"message": "You have insufficient permissions for this operation. Missing scopes: api.responses.write."}}
        self.assertIn("Missing scopes: api.responses.write", agent.run(self.store, agent.OpenAI("sk-test-key-123", url=self.responses), self.world)["ended"])
        FakeMistral.error = None
        FakeMistral.status = 429
        self.assertIn("OpenAI's limit was reached", agent.run(self.store, agent.OpenAI("sk-test-key-123", url=self.responses), self.world)["ended"])


class Keys(unittest.TestCase):
    """A visitor's key: whose it is, told from how it starts, and the model it runs."""

    def test_a_key_tells_its_provider_by_how_it_starts(self) -> None:
        for key, whose in (("sk-ant-api03-" + "a" * 40, "claude"), ("sk-proj-" + "b" * 40, "openai"), ("sk-" + "c" * 40, "openai"),
                           ("sk-svcacct-" + "d" * 40, "openai"), ("e" * 32, "mistral"), ("SK-ANT-" + "f" * 32, "mistral")):
            self.assertEqual(agent.provider(key), whose, key[:10])

    def test_each_kind_of_key_makes_its_own_model_marked_as_the_visitors(self) -> None:
        made = {kind: agent.visitor_model(key, {}) for kind, key in serve.KEY_KINDS.items()}
        self.assertEqual({k: type(m) for k, m in made.items()}, {"mistral": agent.Mistral, "claude": agent.Claude, "openai": agent.OpenAI})
        self.assertEqual({k: m.name for k, m in made.items()},
                         {"mistral": agent.MODEL, "claude": agent.CLAUDE_VISITOR, "openai": agent.OPENAI_MODEL})
        self.assertEqual({k: m.name for k, m in made.items()}, agent.visitor_models({}))
        self.assertTrue(all(m.theirs for m in made.values()))  # a refusal of it is said to the visitor, in their words
        self.assertEqual({k: m.url for k, m in made.items()}, {"mistral": agent.MISTRAL, "claude": agent.ANTHROPIC, "openai": agent.OPENAI})
        self.assertEqual([agent.label(made[k]).split(" · ")[0] for k in ("mistral", "claude", "openai")], ["Mistral", "Claude", "OpenAI"])
        for kind, key in serve.KEY_KINDS.items():
            self.assertTrue(serve.KEY_SHAPE.fullmatch(key))
            self.assertEqual(agent.provider(key), kind)

    def test_the_shell_can_name_another_model_for_each(self) -> None:
        env = {"MISTRAL_MODEL": "mistral-small-latest", "CLAUDE_MODEL": "claude-sonnet-5-5", "OPENAI_MODEL": "gpt-5.4-mini"}
        self.assertEqual({kind: agent.visitor_model(key, env).name for kind, key in serve.KEY_KINDS.items()},
                         {"mistral": "mistral-small-latest", "claude": "claude-sonnet-5-5", "openai": "gpt-5.4-mini"})
        key = serve.KEY_KINDS["openai"]
        self.assertEqual([agent.visitor_model(key, e).tier for e in ({}, {"OPENAI_TIER": "default"}, {"OPENAI_TIER": "flex"})],
                         ["priority", None, "flex"])
        self.assertEqual([agent.visitor_model(key, e).reasoning for e in ({}, {"OPENAI_REASONING": "none"})], ["low", "none"])

    def test_a_key_as_long_as_openais_has_the_shape_of_one(self) -> None:
        self.assertTrue(serve.KEY_SHAPE.fullmatch("sk-proj-" + "A1_b-" * 40))  # 208 characters
        self.assertFalse(serve.KEY_SHAPE.fullmatch("sk-proj-" + "a" * 260))
        self.assertFalse(serve.KEY_SHAPE.fullmatch("sk-proj-with a space" + "a" * 20))


class Slow(agent.Recorded):
    def chat(self, messages, tools):
        time.sleep(0.4)
        return super().chat(messages, tools)


class OverHTTP(unittest.TestCase):
    def serve(self, model, visitor=None) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        handler = serve.handler(self.data / "no-store.rl", self.port, data=self.data, agent_model=model,
                                agent_off=None if model else "The agent needs a Mistral key.", visitor_model=visitor)
        self.server = ThreadingHTTPServer(("127.0.0.1", self.port), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, method: str, path: str, form: dict | None = None, key: str | None = None) -> tuple[int, dict, bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        headers = {"Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/x-www-form-urlencoded",
                   **({serve.KEY_HEADER: key} if key else {})}
        conn.request(method, path, body="&".join(f"{k}={v}" for k, v in (form or {}).items()), headers=headers)
        res = conn.getresponse()
        out = (res.status, dict(res.getheaders()), res.read())
        conn.close()
        return out

    def until_stopped(self, page: str) -> dict:
        for _ in range(240):
            run = json.loads(self.ask("GET", page + "frontier.json")[2])["agent"]
            if run and not run["running"]:
                return run
            time.sleep(0.25)
        self.fail("the agent did not stop")

    def test_the_page_starts_the_agent_and_a_click_waits_for_it(self) -> None:
        self.serve(lambda: Slow(RECORDED))
        page = self.ask("POST", "/i", {"demo": "praxanto"})[1]["Location"]
        status, _, body = self.ask("POST", page + "agent")
        self.assertEqual(status, 202, body)
        status, _, body = self.ask("POST", page + "follow", {"frontier": "zone:praxanto.example"})
        self.assertEqual(status, 409)
        self.assertIn("agent is choosing", json.loads(body)["refused"])
        self.assertEqual(self.ask("POST", page + "agent")[0], 409)  # one run at a time
        run = self.until_stopped(page)
        self.assertEqual((run["moves"], run["ended"]), (11, "nothing is left on the frontier to follow"))
        self.assertEqual([t["move"] for t in run["turns"] if t.get("move")], [f"m{i}" for i in range(1, 12)])
        # each move carries what the chat's card says: which move, on what, and how the graph grew
        made = [t for t in run["turns"] if t.get("move")]
        self.assertTrue(all(t["kind"] and t["target"] and len(t["nodes"]) == 2 for t in made), made[0])
        self.assertTrue(all(a["nodes"][1] == b["nodes"][0] for a, b in zip(made, made[1:])))

    def test_stop(self) -> None:
        self.serve(lambda: Slow(RECORDED))
        page = self.ask("POST", "/i", {"demo": "praxanto"})[1]["Location"]
        self.ask("POST", page + "agent")
        time.sleep(0.6)
        self.assertEqual(json.loads(self.ask("POST", page + "agent/stop")[2]), {"stopping": True})
        run = self.until_stopped(page)
        self.assertEqual(run["ended"], "stopped by the person watching")
        self.assertLess(run["moves"], 11)

    def test_a_visitors_key_runs_the_agent_and_is_kept_nowhere(self) -> None:
        key, given = "VisitorKey0123456789abcdefABCDEF", []

        def visitor(k: str):
            given.append(k)
            return Slow(RECORDED)
        self.serve(None, visitor)
        page = self.ask("POST", "/i", {"demo": "praxanto"})[1]["Location"]
        frontier = json.loads(self.ask("GET", page + "frontier.json")[2])
        self.assertEqual((frontier["agent_off"], frontier["bring_key"]), ("The agent needs a Mistral key.", Slow(RECORDED).name))
        self.assertEqual(frontier["bring_keys"], dict.fromkeys(("mistral", "claude", "openai"), Slow(RECORDED).name))
        self.assertIn(b'<meta name="bring-key"', self.ask("GET", page)[2])
        self.assertEqual(self.ask("POST", page + "agent")[0], 409)                        # no key of ours, and none sent
        self.assertEqual(self.ask("POST", page + "agent", key="not a key\t!")[0], 400)  # not the shape of one
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status, _, body = self.ask("POST", page + "agent", key=key)
            self.assertEqual((status, json.loads(body)["yours"]), (202, True), body)
            run = self.until_stopped(page)
        self.assertEqual((run["moves"], run["yours"]), (11, True))
        self.assertEqual(given[-1], key)
        self.assertNotIn(key, out.getvalue() + err.getvalue())  # not printed, not logged
        for f in self.data.rglob("*"):                           # and not in anything the run wrote
            if f.is_file():
                self.assertNotIn(key.encode(), f.read_bytes(), f)

    def test_a_key_is_not_taken_where_the_server_takes_none(self) -> None:
        self.serve(None)
        page = self.ask("POST", "/i", {"demo": "praxanto"})[1]["Location"]
        self.assertEqual(self.ask("POST", page + "agent", key="VisitorKey0123456789abcdefABCDEF")[0], 409)
        self.assertIsNone(json.loads(self.ask("GET", page + "frontier.json")[2])["bring_key"])
        self.assertIsNone(json.loads(self.ask("GET", page + "frontier.json")[2])["bring_keys"])
        self.assertNotIn(b'<meta name="bring-key"', self.ask("GET", page)[2])

    def test_the_setup_screen_keeps_the_key_out_of_the_form(self) -> None:
        self.serve(None, lambda k: Slow(RECORDED))
        status, _, body = self.ask("GET", "/new?sim=praxanto")
        self.assertEqual(status, 200)
        self.assertIn(b'id="mistral-key" type="password"', body)
        field = body[body.index(b'id="mistral-key"') - 8:body.index(b'id="mistral-key"') + 400]
        self.assertNotIn(b" name=", field)  # a field with no name is never sent with the form
        self.assertIn(b'action="/i"', body)
        self.assertIn(b'name="sim" value="praxanto"', body)
        self.assertIn(b'action="/new"', self.ask("GET", "/me")[2])
        self.assertEqual(self.ask("GET", "/new?sim=nowhere")[0], 303)

    def test_the_setup_screen_says_which_provider_and_model_each_key_runs(self) -> None:
        self.serve(None, lambda k: agent.visitor_model(k, {}))
        said = " ".join(self.ask("GET", "/new?sim=praxanto")[2].decode().split())
        self.assertIn("A key from Mistral, Anthropic or OpenAI runs the agent and Ask.", said)
        for where, model in (("api.anthropic.com", agent.CLAUDE_VISITOR), ("api.openai.com", agent.OPENAI_MODEL), ("api.mistral.ai", agent.MODEL)):
            self.assertIn(f"{where}, where it runs {model}", said)
        self.assertIn(f"{agent.OPENAI_MODEL} on OpenAI's priority tier, which is faster and which OpenAI bills at a higher rate", said)

    def test_without_a_key_the_page_is_told_why(self) -> None:
        self.serve(None)
        page = self.ask("POST", "/i", {"demo": "praxanto"})[1]["Location"]
        status, _, body = self.ask("POST", page + "agent")
        self.assertEqual((status, json.loads(body)["refused"]), (409, "The agent needs a Mistral key."))
        self.assertEqual(json.loads(self.ask("GET", page + "frontier.json")[2])["agent_off"], "The agent needs a Mistral key.")


if __name__ == "__main__":
    unittest.main()
