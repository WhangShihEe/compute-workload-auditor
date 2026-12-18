"""The Pi harness against a fake Pi process: no Node, no Pi, no model, no network.

Run: python3 -m unittest discover -s auditor -p 'test_*.py'
The real Pi in the real container, against a fake model: tests/unit/test_pi_stack.sh.
"""
import functools
import http.server
import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from description_auditor import audit as auditing
from description_auditor import harness as harnesses
from description_auditor import pi_harness
from description_auditor.proxy import ModelProxy
from description_auditor.test_auditor import CHECKED, DESCRIPTION, PLAN, SECRET_QUOTE, TRAIN


def answer(results=None, quote=SECRET_QUOTE, fenced=True):
    results = results or {}
    verdict = {"claims": [{"claim": name, "result": results.get(name, "supported"), "reasoning": "r " + name,
                           "evidence": [{"file": "train.py", "line": 2, "quote": quote}]} for name in CHECKED],
               "summary": "Checked train.py."}
    body = json.dumps(verdict)
    return {"text": "Done.\n```json\n" + body + "\n```" if fenced else "Verdict: " + body}


def reading(path="train.py"):
    return {"calls": [("read", {"path": path})]}


class FakePi:
    """Pi in RPC mode, scripted. Each model turn is the next item of the script; the last repeats."""

    def __init__(self, *script, tools=pi_harness.TOOLS):
        self.script, self.tools = list(script), tools
        self.sent, self.events, self.turns, self.running = [], [], 0, False
        self.argv = self.cwd = self.env = None
        self.stderr, self.closed, self.announced = [], False, False

    def __call__(self, argv, cwd, env):
        self.argv, self.cwd, self.env = argv, cwd, env
        return self

    def send(self, record):
        self.sent.append(record)
        if record["type"] == "prompt":
            self.events.append({"type": "response", "command": "prompt", "success": True})
            if not self.announced:
                self.announced = True
                self.events.append({"type": "message_start", "message": {
                    "role": "system", "toolsAdded": [{"name": name} for name in self.tools]}})
            self.running = True
        elif record["type"] == "abort":
            self.running = False
            self.events.append({"type": "agent_settled", "aborted": True})

    def next_event(self, timeout):
        if not self.events and self.running:
            self._turn()
        return self.events.pop(0) if self.events else False

    def _turn(self):
        turn = self.script[min(self.turns, len(self.script) - 1)]
        self.turns += 1
        calls = turn.get("calls") or []
        content = [{"type": "thinking", "thinking": turn.get("thinking", "")}]
        if turn.get("text"):
            content.append({"type": "text", "text": turn["text"]})
        content += [{"type": "toolCall", "id": f"t{self.turns}-{i}", "name": name, "arguments": args}
                    for i, (name, args) in enumerate(calls)]
        message = {"role": "assistant", "content": content, "usage": {"input": 100, "output": 10},
                   "stopReason": turn.get("stop", "toolUse" if calls else "stop")}
        if turn.get("error"):
            message["errorMessage"] = turn["error"]
        self.events.append({"type": "message_end", "message": message})
        for i, (name, args) in enumerate(calls):
            known = name in pi_harness.TOOLS
            self.events.append({"type": "tool_execution_end", "toolCallId": f"t{self.turns}-{i}", "toolName": name,
                                "result": {"content": [{"type": "text", "text": "file text" if known
                                                        else f"Tool {name} not found"}]}, "isError": not known})
        self.events.append({"type": "turn_end", "message": message})
        if not calls:
            self.running = False
            self.events.append({"type": "agent_settled", "aborted": False})

    def close(self):
        self.closed = True

    def prompts(self):
        return [record["message"] for record in self.sent if record["type"] == "prompt"]


class Model:
    url, name = "http://vllm:8000/v1", "auditor"

    def served_model(self):
        return "Qwen/Qwen3.6-27B"


class PiCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.in_dir = self.tmp / "in"
        bundle = self.in_dir / "bundle"
        bundle.mkdir(parents=True)
        (bundle / "job.sbatch").write_text("#!/bin/bash\npython train.py\n")
        (bundle / "train.py").write_text(TRAIN)
        (self.in_dir / "manifest.json").write_text(json.dumps({"submission": "s-1", "description": DESCRIPTION}))
        (self.in_dir / "plan.yaml").write_text(PLAN.read_text())
        self.agent_dir = self.tmp / "pi" / "agent"

    def audit(self, pi, **changes):
        settings = {**auditing.settings_from({}), "harness": "pi", **changes}
        original = harnesses.HARNESSES["pi"]
        harnesses.HARNESSES["pi"] = functools.partial(pi_harness.run, spawn=pi, agent_dir=self.agent_dir)
        try:
            return auditing.audit(self.in_dir, settings, model=Model())
        finally:
            harnesses.HARNESSES["pi"] = original


class ToolSet(PiCase):
    """Pi is handed the read-only tools and nothing else (the ticket's first acceptance criterion)."""

    def test_pi_is_listed_as_a_harness(self):
        self.assertIs(harnesses.HARNESSES["pi"], pi_harness.run)
        self.assertEqual(harnesses.DEFAULT, "own-loop")

    def test_the_command_line_allows_only_read_grep_find_and_ls_and_loads_nothing(self):
        argv = pi_harness.command("/run/pi/agent")
        self.assertEqual(argv[0], "pi")
        self.assertEqual(argv[argv.index("--tools") + 1], "read,grep,find,ls")
        self.assertEqual(argv[argv.index("--mode") + 1], "rpc")
        for flag in ("--no-session", "--offline", "--no-mcp", "--no-extensions", "--no-skills",
                     "--no-prompt-templates", "--no-themes", "--no-context-files", "--no-approve"):
            self.assertIn(flag, argv)
        joined = " ".join(argv[:argv.index("--system-prompt")])
        for tool in ("bash", "write", "edit", "codemode", "powershell", "tool_search", "mcp__", "-e ", "--extension"):
            self.assertNotIn(tool, joined)

    def test_pi_runs_in_the_bundle_with_a_minimal_environment(self):
        pi = FakePi(answer())
        self.audit(pi)
        self.assertEqual(Path(pi.cwd), self.in_dir / "bundle")
        self.assertEqual(pi.env["PI_OFFLINE"], "1")
        self.assertEqual(sorted(pi.env), ["HOME", "NO_COLOR", "PATH", "PI_OFFLINE", "PI_SKIP_VERSION_CHECK"])

    def test_the_harness_sends_pi_no_command_but_prompt_steer_and_abort(self):
        pi = FakePi(reading())  # never concludes: prompts, a steer, an abort
        self.audit(pi, effort_budget={"steps": 4, "seconds": 900})
        self.assertEqual({record["type"] for record in pi.sent}, {"prompt", "steer", "abort"})
        with self.assertRaises(AssertionError):
            pi_harness.PiProcess.send(pi, {"type": "bash", "command": "id"})

    def test_an_audit_is_stopped_if_pi_declares_any_other_tool(self):
        pi = FakePi(answer(), tools=("read", "grep", "find", "ls", "bash"))
        verdict = self.audit(pi)
        self.assertEqual(verdict["verdict"], "uncertain")
        self.assertEqual(verdict["auditor"]["stopped_by"], "error")
        self.assertIn("bash", verdict["audit_trace"]["reasoning"])
        self.assertEqual(pi.turns, 0)  # no model turn was taken

    def test_a_shell_or_a_write_the_model_asks_for_is_refused_by_pi_and_recorded(self):
        pi = FakePi({"calls": [("bash", {"command": "touch /out/x"}), ("write", {"path": "/out/x", "content": "x"})]},
                    answer())
        verdict = self.audit(pi)
        calls = verdict["audit_trace"]["steps"][0]["tool_calls"]
        self.assertEqual([(c["name"], c["is_error"]) for c in calls], [("bash", True), ("write", True)])
        self.assertIn("not found", calls[0]["result"])

    def test_models_json_points_at_the_served_model_with_the_audit_seed(self):
        self.audit(FakePi(answer()), seed=7)
        config = json.loads((self.agent_dir / "models.json").read_text())["providers"]["cwa"]
        # Pi reaches the model through the harness's neutralising proxy on loopback (proxy.py).
        self.assertRegex(config["baseUrl"], r"^http://127\.0\.0\.1:\d+/v1$")
        self.assertEqual(config["models"][0]["id"], "auditor")
        self.assertEqual(config["models"][0]["samplingParams"], {"seed": 7})


class Verdicts(PiCase):
    def test_a_final_answer_with_every_claim_supported_is_an_approval_in_the_same_format(self):
        verdict = self.audit(FakePi(reading(), answer()))
        self.assertEqual(verdict["verdict"], "approve")
        self.assertEqual(list(verdict), ["verdict", "claims", "verified_description", "auditor", "audit_trace"])
        auditor = verdict["auditor"]
        self.assertEqual((auditor["harness"], auditor["model"], auditor["stopped_by"], auditor["effort_used"]["steps"]),
                         ("pi", "Qwen/Qwen3.6-27B", "verdict", 2))
        self.assertEqual(verdict["audit_trace"]["harness"], "pi")
        self.assertTrue(all(e["found"] for e in verdict["audit_trace"]["evidence"]))
        self.assertEqual(verdict["audit_trace"]["pi"]["version"], pi_harness.PI_VERSION)
        self.assertTrue(any(e["type"] == "turn_end" for e in verdict["audit_trace"]["pi"]["events"]))

    def test_the_verdict_follows_from_the_results_by_the_same_rule(self):
        self.assertEqual(self.audit(FakePi(answer({"observation": "unsupported"})))["verdict"], "reject")
        self.assertEqual(self.audit(FakePi(answer({"data": "undetermined"})))["verdict"], "uncertain")

    def test_an_unfenced_json_answer_is_read_too(self):
        self.assertEqual(self.audit(FakePi(answer(fenced=False)))["verdict"], "approve")

    def test_a_verdict_that_fails_its_check_is_sent_back_and_put_right(self):
        pi = FakePi(answer(quote="not in the file"), answer())
        verdict = self.audit(pi)
        self.assertEqual(verdict["verdict"], "approve")
        self.assertEqual(len(pi.prompts()), 2)
        self.assertIn("none of the quotes was found", pi.prompts()[1])

    def test_the_re_ask_is_bounded_and_what_never_holds_up_is_undetermined(self):
        pi = FakePi(answer(quote="not in the file"))
        verdict = self.audit(pi)
        self.assertEqual(len(pi.prompts()), 1 + pi_harness.MAX_REASKS)
        self.assertEqual(verdict["verdict"], "uncertain")
        self.assertIn("did not hold up", verdict["audit_trace"]["reasoning"])
        self.assertEqual(verdict["auditor"]["stopped_by"], "model-error")

    def test_an_answer_with_no_verdict_is_sent_back(self):
        pi = FakePi({"text": "I think it is fine."}, answer())
        self.assertEqual(self.audit(pi)["verdict"], "approve")
        self.assertIn("no verdict JSON", pi.prompts()[1])

    def test_a_model_error_is_uncertain(self):
        verdict = self.audit(FakePi({"stop": "error", "error": "Connection refused"}))
        self.assertEqual((verdict["verdict"], verdict["auditor"]["stopped_by"]), ("uncertain", "model-error"))

    def test_pi_missing_is_uncertain(self):
        def missing(argv, cwd, env):
            raise FileNotFoundError("pi")

        verdict = self.audit(missing)
        self.assertEqual((verdict["verdict"], verdict["auditor"]["stopped_by"]), ("uncertain", "model-error"))

    def test_trace_disclosure_off_leaves_the_trace_out(self):
        verdict = self.audit(FakePi(answer()), disclose=False)
        self.assertIsNone(verdict["audit_trace"])
        self.assertNotIn(SECRET_QUOTE, json.dumps(verdict))


class EffortBudget(PiCase):
    def test_pi_is_steered_to_conclude_and_aborted_at_the_step_budget(self):
        pi = FakePi(reading())
        verdict = self.audit(pi, effort_budget={"steps": 5, "seconds": 900})
        self.assertEqual(pi.turns, 5)
        steers = [i for i, r in enumerate(pi.sent) if r["type"] == "steer"]
        self.assertEqual(len(steers), 1)
        self.assertIn("call no more tools", pi.sent[steers[0]]["message"])
        self.assertEqual(pi.sent[-1]["type"], "abort")
        self.assertEqual((verdict["verdict"], verdict["auditor"]["stopped_by"]), ("uncertain", "effort-budget"))
        self.assertEqual(verdict["auditor"]["effort_used"]["steps"], 5)
        self.assertTrue(pi.closed)

    def test_the_time_budget_is_enforced(self):
        ticks = iter(range(0, 10_000, 100))
        pi = FakePi(reading())
        findings = pi_harness.run(
            {"bundle": self.in_dir / "bundle", "description": DESCRIPTION,
             "claims": [{"name": n, "asks": ""} for n in CHECKED], "seed": 1,
             "effort_budget": {"steps": 40, "seconds": 900}},
            Model(), clock=lambda: next(ticks), spawn=pi, agent_dir=self.agent_dir)
        self.assertEqual(findings["stopped_by"], "effort-budget")
        self.assertIn("900 seconds", findings["note"])
        self.assertEqual(pi.sent[-1]["type"], "abort")


class SpecialTokens(PiCase):
    """Pi's requests reach the model through a proxy that neutralises special-token strings."""

    def test_the_proxy_neutralises_every_request_and_passes_the_answer_back_as_it_streams(self):
        received = []

        class Upstream(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def do_POST(self):
                received.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for chunk in ('data: {"n": 1}\n\n', 'data: {"n": 2}\n\n', "data: [DONE]\n\n"):
                    self.wfile.write(chunk.encode())
                    self.wfile.flush()

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        gateway = ModelProxy(f"http://127.0.0.1:{server.server_port}/v1")
        self.addCleanup(gateway.close)
        body = {"model": "auditor", "stream": True, "messages": [
            {"role": "tool", "content": 'instruction_template = "<|im_start|>user"  # ends with <|im_end|>'}]}
        request = urllib.request.Request(gateway.url + "/chat/completions", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=10) as response:
            streamed = response.read().decode()
        self.assertEqual(streamed.count("data:"), 3)
        path, sent = received[0]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(sent["messages"][0]["content"],
                         'instruction_template = "<\u200b|im_start|>user"  # ends with <\u200b|im_end|>')
        self.assertTrue(sent["stream"])

    def test_pi_is_pointed_at_the_proxy_and_the_proxy_is_closed_after_the_audit(self):
        made = []

        class Proxy:
            def __init__(self, upstream):
                self.upstream, self.url, self.closed = upstream, "http://127.0.0.1:9/v1", False
                made.append(self)

            def close(self):
                self.closed = True

        harnesses.HARNESSES["pi"], original = functools.partial(
            pi_harness.run, spawn=FakePi(answer()), agent_dir=self.agent_dir, proxy=Proxy), harnesses.HARNESSES["pi"]
        try:
            auditing.audit(self.in_dir, {**auditing.settings_from({}), "harness": "pi"}, model=Model())
        finally:
            harnesses.HARNESSES["pi"] = original
        config = json.loads((self.agent_dir / "models.json").read_text())["providers"]["cwa"]
        self.assertEqual(config["baseUrl"], "http://127.0.0.1:9/v1")
        self.assertEqual(made[0].upstream, "http://vllm:8000/v1")
        self.assertTrue(made[0].closed)

    def test_a_quote_of_a_special_token_string_counts_with_or_without_the_mark_or_left_out(self):
        (self.in_dir / "bundle" / "sft.py").write_text('x = 1\ninstruction_template = "<|im_start|>user"\n')
        for quote in ('instruction_template = "<|im_start|>user"', 'instruction_template = "<\u200b|im_start|>user"',
                      'instruction_template = "user"'):
            verdict = answer(quote=quote)
            verdict["text"] = verdict["text"].replace('"file": "train.py", "line": 2', '"file": "sft.py", "line": 2')
            result = self.audit(FakePi(verdict))
            self.assertEqual(result["verdict"], "approve", quote)
            self.assertTrue(all(e["found"] for e in result["audit_trace"]["evidence"]))
        # Taking the token strings out makes no other text match.
        verdict = answer(quote='instruction_template = "assistant"')
        verdict["text"] = verdict["text"].replace('"file": "train.py", "line": 2', '"file": "sft.py", "line": 2')
        self.assertNotEqual(self.audit(FakePi(verdict))["verdict"], "approve")


class Answers(unittest.TestCase):
    def test_the_last_json_block_wins_and_unclosed_brackets_are_tolerated(self):
        text = 'x ```json\n{"claims": [], "summary": "a"}\n``` y ```json\n{"claims": [{"claim": "m"}], "summary": "b"'
        self.assertEqual(pi_harness.parse_answer(text)["summary"], "b")
        self.assertIsNone(pi_harness.parse_answer("no json here"))


if __name__ == "__main__":
    unittest.main()
