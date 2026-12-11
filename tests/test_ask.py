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
    "orgs": {"Amazon": {"incorporated_in": "US", "entity": "Amazon.com, Inc."}, "Microsoft": {"incorporated_in": "US"},
             "Supabase, Inc.": {"incorporated_in": "US"}, "Hetzner": {"incorporated_in": "DE"}, "Langfuse": {"incorporated_in": "DE"},
             "ClickHouse, Inc.": {"incorporated_in": "US"}, "Mystery": {"incorporated_in": "unknown"}},
    "eu": ["DE", "FR"],
    "acquired": [{"org": "Langfuse", "by": "ClickHouse, Inc.", "date": "2026-01-16", "source": "https://example.org"}],
    "questions": [{"kind": "region", "status": "open", "text": "Where does Supabase run for booking?", "repo": "booking", "subject": "Supabase"},
                  {"kind": "region", "status": "open", "text": "Where does Azure run for game?", "repo": "game", "subject": "Azure"},
                  {"kind": "incorporation", "status": "open", "text": "Where is Mystery incorporated?", "repo": None, "subject": "Mystery"},
                  {"kind": "region", "status": "closed", "text": "Answered", "repo": "booking", "subject": "AWS"}],
    "services": {"AWS": {"operators": ["Amazon"]}, "Supabase": {"operators": ["Supabase, Inc."]}, "Azure": {"operators": ["Microsoft"]},
                 "Langfuse": {"kind": "self-hostable", "operators": []}, "Mystery API": {"kind": "hosted", "operators": ["Mystery"]}},
    "answers": {
        "Amazon": {"rows": [{"repo": "booking", "chain": ["Supabase", "AWS"]}], "deploys": [], "fronts": [], "regions": []},
        "Supabase, Inc.": {"rows": [{"repo": "booking", "chain": ["Supabase"]}, {"repo": "billing", "chain": ["Supabase"]}]},
        "Microsoft": {"rows": [{"repo": "game", "chain": ["Azure"]}]},
        "Mystery": {"rows": [{"repo": "billing", "chain": ["Mystery API"], "file": "pay.py", "candidate": "documented, not confirmed"}]},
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
        self.assertEqual((amazon["organisation"], amazon["reached_here"], amazon["through"]), ("Amazon", True, {"booking": ["Supabase"]}))
        billing = ask.Scope(FACTS, {**HERE, "repo": "billing"})
        self.assertEqual(ask.reaches(billing, "Mystery")["through"], {"billing": ["Mystery API (candidate only)"]})
        listed = {o["organisation"]: o for o in ask.organisations(ask.Scope(FACTS, {**HERE, "repo": ""}))["organisations"]}
        self.assertEqual((listed["Amazon"]["incorporated_in"], listed["Amazon"]["in_the_eu"]), ("US", False))
        self.assertEqual((listed["Mystery"]["incorporated_in"], listed["Mystery"]["only_through_candidates"]), ("not known yet", True))
        microsoft = ask.reaches(scope, "Microsoft")
        self.assertEqual((microsoft["reached_here"], microsoft["other_workspaces_that_reach_it"]), (False, ["Fun"]))
        self.assertIn("Amazon", ask.reaches(scope, "Amazn")["closest"])
        self.assertEqual([o["organisation"] for o in ask.organisations(scope)["organisations"]], ["Amazon", "Supabase, Inc."])

    def test_a_lookup_gives_its_counts_and_every_project(self) -> None:
        # a count the model says is one a lookup gave: with a list and no count, a model counts for itself, or says the
        # length of a list that was cut short
        many = {**FACTS, "repos": [f"p{n:02}" for n in range(20)], "workspaces": {"workspaces": [
                    {"key": "big", "name": "Big", "label": "Big", "repos": [f"p{n:02}" for n in range(20)]}]},
                "answers": {"Amazon": {"rows": [{"repo": f"p{n:02}", "chain": ["AWS"]} for n in range(18)]}}}
        amazon = ask.reaches(ask.Scope(many, {}), "Amazon")
        self.assertEqual((amazon["projects_that_reach_it_here"], len(amazon["projects_here"]), len(amazon["through"]), amazon["more_projects_not_listed"]),
                         (18, 18, 18, 0))
        listed = ask.organisations(ask.Scope(FACTS, {}))
        self.assertEqual((listed["organisations_reached"], listed["incorporated_outside_the_eu"], listed["incorporated_in_the_eu"],
                          listed["country_not_known_yet"]), (4, 3, 0, 1))
        outside = ask.what_if(ask.Scope(FACTS, {}), outside_eu=True)  # ClickHouse, Inc. is in the graph, and no code reaches it
        self.assertEqual((outside["organisations_dark"], outside["dark_and_reached_by_code_here_count"]), (4, 3))
        self.assertEqual(outside["dark_and_reached_by_code_here"], ["Amazon", "Microsoft", "Supabase, Inc."])
        self.assertEqual((outside["reach_none_of_them_count"], outside["incorporation_not_known_but_reached_here_count"]), (0, 1))
        paris = ask.runs_in(ask.Scope(FACTS, {}, where=WHERE), "eu-west-3")
        self.assertEqual((paris["found_there"], paris["no_region_written_for_count"]), (1, 1))

    def test_show_names_only_what_the_graph_holds_in_scope(self) -> None:
        scope = ask.Scope(FACTS, HERE)
        self.assertEqual(ask.check(scope, {"org": "amazon", "lens": "runs"}), ({"org": "Amazon", "lens": "runs"}, []))
        ok, refused = ask.check(scope, {"org": "Microsoft"})
        self.assertEqual(ok, {})
        self.assertIn("no scanned code in booking reaches Microsoft", refused[0])
        self.assertEqual(ask.check(scope, {"org": "Microsoft", "ws": "", "repo": ""})[0], {"org": "Microsoft", "ws": "", "repo": ""})
        self.assertIn("not in the workspace clinic", ask.check(scope, {"repo": "game"})[1][0])
        self.assertIn("is not in the graph", ask.check(scope, {"org": "Oracle"})[1][0])
        self.assertEqual(ask.check(scope, {"view": "sideways"})[1], ["view 'sideways': it is breaks, where or graph"])
        self.assertEqual(ask.check(scope, {"ws": "fun"})[0], {"ws": "fun", "repo": ""})  # the project on screen is not in it

    def test_nothing_widens_unless_the_reader_presses_it(self) -> None:
        scope = ask.Scope(FACTS, HERE)
        self.assertEqual(ask.offer(scope, "Microsoft", None),
                         {"label": "Show for every workspace", "patch": {"view": "breaks", "org": "Microsoft", "ws": "", "repo": ""}})
        billing = ask.Scope(FACTS, {**HERE, "repo": "billing"})
        self.assertEqual(ask.offer(billing, "Amazon", None)["patch"], {"view": "breaks", "org": "Amazon", "repo": ""})
        self.assertIsNone(ask.offer(scope, "Amazon", None))


WHERE = {"places": {"Paris": {"country": "FR"}, "Frankfurt": {"country": "DE"}},
         "assets": [{"repo": "booking", "service": "AWS", "code": "eu-west-3", "place": "Paris", "evidence": "app.py:3", "basis": "hostname"},
                    {"repo": "game", "service": "Azure", "code": "germanywestcentral", "place": "Frankfurt"},
                    {"repo": "billing", "service": "Mystery API", "code": None, "place": None}]}


class Questions(unittest.TestCase):
    """The lookups beyond one organisation: several at once, places, control, evidence, what is not known."""

    def test_what_if_a_country_or_everything_outside_the_eu(self) -> None:
        clinic = ask.Scope(FACTS, {**HERE, "repo": ""})
        us = ask.what_if(clinic, country="United States")
        self.assertEqual((us["projects_in_scope"], us["projects_reached"]), (2, 2))
        self.assertEqual(sorted(us["reached"]["booking"]), ["Amazon", "Supabase, Inc."])
        self.assertEqual(us["reach_none_of_them"], [])  # billing reaches Supabase, Inc.
        self.assertEqual(us["incorporation_not_known_but_reached_here"], ["Mystery"])
        outside = ask.what_if(ask.Scope(FACTS, {}), outside_eu=True)
        self.assertNotIn("Hetzner", outside["dark"])
        self.assertIn("game", outside["reached"])
        named = ask.what_if(clinic, organisations=["azure", "Oracle"])
        self.assertEqual((named["dark"], named["not_in_graph"], named["projects_reached"]), (["Microsoft"], ["Oracle"], 0))

    def test_runs_in_a_region_a_city_or_a_country(self) -> None:
        every = ask.Scope(FACTS, {}, where=WHERE)
        self.assertEqual([r["service"] for r in ask.runs_in(every, "eu-west-3")["runs_there"]], ["AWS"])
        self.assertEqual([r["service"] for r in ask.runs_in(every, "Germany")["runs_there"]], ["Azure"])
        self.assertEqual(ask.runs_in(every, "paris")["no_region_written_for"], ["Mystery API"])
        self.assertEqual(ask.runs_in(ask.Scope(FACTS, HERE, where=WHERE), "Germany")["runs_there"], [])  # game is not in scope
        self.assertIn("refused", ask.runs_in(ask.Scope(FACTS, HERE), "Paris"))

    def test_who_controls_an_organisation_or_a_service(self) -> None:
        scope = ask.Scope(FACTS, HERE)
        langfuse = ask.who_controls(scope, "Langfuse")  # also a self-hostable service: the company is meant
        self.assertEqual((langfuse["organisation"], langfuse["incorporated_in"], langfuse["in_the_eu"]), ("Langfuse", "DE", True))
        self.assertEqual(langfuse["acquired_by"][0]["by"], "ClickHouse, Inc.")
        self.assertEqual([o["organisation"] for o in ask.who_controls(scope, "aws")["operators"]], ["Amazon"])
        bracketed = {**FACTS, "orgs": {**FACTS["orgs"], "Qovery (BIRDSIGHT SAS)": {"incorporated_in": "FR"}},
                     "services": {**FACTS["services"], "Qovery AI gateway": {"operators": ["Qovery (BIRDSIGHT SAS)"]}}}
        gateway = ask.who_controls(ask.Scope(bracketed, HERE), "Qovery AI gateway")["operators"][0]
        self.assertEqual((gateway["organisation"], gateway["incorporated_in"]), ("Qovery (BIRDSIGHT SAS)", "FR"))
        self.assertEqual(ask.org_named(bracketed, "qovery ai gateway"), "Qovery (BIRDSIGHT SAS)")
        # the brand or the company on its own, and a service by its first words, when only one fits
        self.assertEqual(ask.org_named(bracketed, "Qovery"), "Qovery (BIRDSIGHT SAS)")
        self.assertEqual(ask.org_named(bracketed, "birdsight sas"), "Qovery (BIRDSIGHT SAS)")
        self.assertEqual(ask.reaches(ask.Scope(bracketed, HERE), "Qovery")["organisation"], "Qovery (BIRDSIGHT SAS)")
        two = {**FACTS, "services": {**FACTS["services"], "Acme AI gateway": {"operators": ["Amazon"]},
                                     "Acme Edge gateway": {"operators": ["Langfuse"]}}}
        self.assertEqual(ask.org_named(two, "Acme"), None)  # two fit: neither is guessed
        self.assertEqual(ask.org_named(two, "Acme Edge"), "Langfuse")
        self.assertEqual(ask.who_controls(scope, "Mystery")["incorporated_in"], "not known yet")
        self.assertIn("closest", ask.who_controls(scope, "Amazn"))

    def test_why_and_how_sure(self) -> None:
        clinic = ask.Scope(FACTS, {**HERE, "repo": ""})
        mystery = ask.why(clinic, "Mystery")
        self.assertEqual((mystery["confirmed"], mystery["candidates"]), (0, 1))
        self.assertEqual(ask.why(clinic, "Amazon", "booking")["evidence"][0]["chain"], ["Supabase", "AWS"])
        self.assertIn("refused", ask.why(clinic, "Amazon", "game"))
        self.assertFalse(ask.why(clinic, "Microsoft")["reached_here"])

    def test_what_is_not_known_and_what_is_next(self) -> None:
        clinic = ask.Scope(FACTS, {**HERE, "repo": ""})
        self.assertEqual(ask.unknowns(clinic)["by_kind"], {"region": 1, "incorporation": 1})
        self.assertEqual(ask.unknowns(clinic, "mystery")["open_questions"], 1)
        self.assertIn("refused", ask.next_moves(clinic))
        moves = ask.next_moves(ask.Scope(FACTS, HERE, frontier=[{"move": "follow", "kind": "repo", "why": "listed"}]))
        self.assertEqual(moves["next"][0]["move"], "follow")

    def test_a_long_answer_is_cut_after_a_whole_sentence(self) -> None:
        self.assertEqual(ask.within("One. Two two. Three three three.", 18), "One. Two two.")
        self.assertEqual(ask.within("short", 18), "short")

    def test_a_sentence_with_a_number_no_tool_returned_is_dropped(self) -> None:
        self.assertEqual(ask.checked_numbers("Two projects reach it. In fact 7 do. eu-west-3 is one.", "eu-west-3 and 2"),
                         "Two projects reach it. eu-west-3 is one.")
        done = ask.answer(Script(call("what_if", {"country": "US"}), words("2 of 2 projects reach a US company. That is 90 percent.")),
                          FACTS, "what if the US cut us off", {**HERE, "repo": ""})
        self.assertEqual(done["text"], "2 of 2 projects reach a US company.")
        # a count a lookup gave is kept: one organisation reached here has no country recorded (Mystery)
        done = ask.answer(Script(call("what_if", {"outside_eu": True}), words("1 organisation reached here has no country recorded. Another 9 do.")),
                          FACTS, "what is outside the EU", {**HERE, "repo": ""})
        self.assertEqual(done["text"], "1 organisation reached here has no country recorded.")


class Turn(unittest.TestCase):
    def test_a_refused_name_is_sent_back_and_the_second_show_is_kept(self) -> None:
        model = Script(call("show", {"org": "Amazn"}), call("show", {"org": "Amazon"}, 2), words("This is what reaches Amazon."))
        done = ask.answer(model, FACTS, "what if amazon goes dark", HERE, history=[{"q": "hello", "a": "hi"}])
        self.assertEqual((done["text"], done["patch"], done["offer"]), ("This is what reaches Amazon.", {"org": "Amazon"}, None))
        told = json.loads(model.seen[1][-1]["content"])
        self.assertIn("Amazon", told["refused"][0])
        shown = json.loads(model.seen[2][-1]["content"])  # what show() puts on screen comes back with its facts
        self.assertEqual(shown["what_it_shows"]["reaches"]["through"], {"booking": ["Supabase"]})
        first = model.seen[0]
        self.assertIn("On screen now: What breaks · organisation Supabase, Inc.", first[0]["content"])
        self.assertEqual([m["role"] for m in first[1:]], ["user", "assistant", "user"])

    def test_nothing_in_scope_is_an_answer_with_a_way_to_widen(self) -> None:
        model = Script(call("reaches", {"organisation": "Microsoft"}), words("Nothing scanned so far in booking reaches Microsoft."))
        done = ask.answer(model, FACTS, "what if microsoft goes dark", HERE)
        self.assertIsNone(done["patch"])
        self.assertEqual(done["offer"]["label"], "Show for every workspace")

    def test_a_list_a_model_wrote_is_shown_as_sentences(self) -> None:
        done = ask.answer(Script(call("what_if", {"country": "US"}), words("- Both projects reach one.\n- **booking**: through Supabase.\n- billing: too.")),
                          FACTS, "what if the US cut us off", {**HERE, "repo": ""})
        self.assertEqual(done["text"], "Both projects reach one. booking: through Supabase. billing: too.")

    def test_the_words_obey_the_rules_code_can_check(self) -> None:
        done = ask.answer(Script(call("show", {"org": "Amazon"}), words("Your **sovereign** stack is safe.")), FACTS, "is it ok", HERE)
        self.assertEqual(done["text"], "The view shows the answer.")
        done = ask.answer(Script(words("It means **who owns** the `company`.")), FACTS, "what is controlled by", HERE)
        self.assertEqual((done["text"], done["patch"]), ("It means who owns the company.", None))

    def test_on_the_graph_the_organisation_looked_up_is_drawn_bright(self) -> None:
        model = Script(call("reaches", {"organisation": "Amazon"}), words("booking reaches Amazon."))
        done = ask.answer(model, FACTS, "what reaches amazon", {**HERE, "view": "graph"})
        self.assertEqual(done["patch"], {"org": "Amazon"})
        model = Script(call("reaches", {"organisation": "Amazon"}), words("booking reaches Amazon."))
        self.assertIsNone(ask.answer(model, FACTS, "what reaches amazon", HERE)["patch"])  # elsewhere, only what show() asks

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
        self.assertEqual([t["name"] for t in first["body"]["tools"]], ["organisations", "reaches", "what_if", "runs_in", "who_controls", "why", "unknowns", "next_moves", "show"])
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
        large = agent.model_from({"MISTRAL_API_KEY": "k", "MISTRAL_MODEL": "mistral-large-latest"})[0]()
        self.assertEqual((large.model, large.reasoning, large.parallel), ("mistral-large-latest", "low", False))
        self.assertIsNone(agent.model_from({"MISTRAL_API_KEY": "k"})[0]().reasoning)


    def test_a_questions_calls_to_mistral_wait_less_than_a_moves(self) -> None:
        class Quick(agent.Mistral):
            def chat(self, messages, tools):
                return {"message": {"content": "Nothing in scope reaches it."}, "usage": {}}
        model = Quick("k")
        self.assertEqual(model.timeout, 25.0)  # the agent's moves
        ask.answer(model, FACTS, "Who runs Qovery?", HERE)
        self.assertEqual(model.timeout, ask.WAIT)


class Failing:
    name = "failing"

    def chat(self, messages, tools):
        raise lead.Refused("Mistral did not answer: timed out")


class OverHTTP(unittest.TestCase):
    def serve(self, askers: dict, visitor=None) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        handler = serve.handler(self.data / "no-store.rl", self.port, data=self.data, askers=askers, visitor_model=visitor)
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

    def post(self, body, origin: str | None = None, key: str | None = None) -> tuple[int, dict]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        conn.request("POST", self.page + "ask", body=data, headers={"Origin": origin or f"http://127.0.0.1:{self.port}",
                                                                    "Content-Type": "application/json",
                                                                    **({serve.KEY_HEADER: key} if key else {})})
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

    def test_the_main_pages_ask_too_and_count_by_visitor(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        import investigations
        meta = investigations.start_demo(Path(tmp.name), "local", "praxanto")
        store = investigations.store_of(Path(tmp.name) / meta["id"], meta)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        handler = serve.handler(store, port, public=True,
                                askers={"mistral": lambda: Script(words("Ask the main graph.")), "claude": None, "default": "mistral"})
        server = ThreadingHTTPServer(("127.0.0.1", port), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        old, serve.ASK_PER_DAY = serve.ASK_PER_DAY, 1
        self.addCleanup(setattr, serve, "ASK_PER_DAY", old)

        def post(address: str) -> tuple[int, dict]:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
            conn.request("POST", "/ask", body=json.dumps({"question": "what breaks?", "link": "#view=breaks"}).encode(),
                         headers={"Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json", "Fly-Client-IP": address})
            res = conn.getresponse()
            out = (res.status, json.loads(res.read()))
            conn.close()
            return out
        self.assertEqual(post("203.0.113.1"), (200, {"text": "Ask the main graph.", "patch": None, "offer": None, "by": "Stand-in · script"}))
        self.assertEqual(post("203.0.113.1")[0], 429)
        self.assertEqual(post("203.0.113.2")[0], 200)
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
        conn.request("GET", "/")
        self.assertIn(b'<meta name="ask" content="Mistral">', conn.getresponse().read())
        conn.close()

    def test_a_visitors_key_answers_where_the_server_has_none(self) -> None:
        key, given = "VisitorKey0123456789abcdefABCDEF", []
        self.serve({"mistral": None, "claude": None, "default": None},
                   lambda k: given.append(k) or Script(words("On the visitor's key.")))
        self.assertEqual(self.post({"question": "q"})[0], 409)  # no key sent, and none here
        self.assertEqual(self.post({"question": "q"}, key="short")[0], 400)
        status, body = self.post({"question": "what breaks?", "link": "#view=breaks"}, key=key)
        self.assertEqual((status, body["text"], body["by"]), (200, "On the visitor's key.", "Stand-in · script · on your key"))
        self.assertEqual(given[-1], key)
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        conn.request("GET", self.page)
        page = conn.getresponse().read()
        conn.close()
        self.assertIn(b'<meta name="bring-key"', page)
        self.assertNotIn(b'<meta name="ask"', page)  # the dock shows only while a key is kept in the tab

    def test_a_refused_key_is_said_so_the_page_can_take_another(self) -> None:
        class Refusing:
            name = "refusing"

            def chat(self, messages, tools):
                raise lead.KeyRefused("Mistral refused your key (401): paste another, or forget it")
        self.serve({"mistral": None, "claude": None, "default": None}, lambda k: Refusing())
        status, body = self.post({"question": "what breaks?"}, key="VisitorKey0123456789abcdefABCDEF")
        self.assertEqual((status, body["key"]), (502, "refused"))
        self.assertIn("paste another", body["failed"])
        status, body = self.post({"question": "q"}, key="short")
        self.assertEqual((status, body["key"]), (400, "refused"))
        self.serve({"mistral": lambda: Failing(), "claude": None, "default": "mistral"})
        self.assertNotIn("key", self.post({"question": "what breaks?"})[1])  # a model that did not answer is not a key

    def test_off_without_a_key(self) -> None:
        self.serve({"mistral": None, "claude": None, "default": None})
        self.assertEqual(self.post({"question": "q"})[0], 409)
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        conn.request("GET", self.page)
        self.assertNotIn(b'<meta name="ask"', conn.getresponse().read())
        conn.close()


if __name__ == "__main__":
    unittest.main()
