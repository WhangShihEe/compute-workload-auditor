"""Checks on the policy auditor with a fake model: no network, no GPU.

Run: python3 -m unittest discover -s auditor -p 'test_*.py'
The real-model check is separate (docs/policy-auditor.md).
"""
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import policy_auditor as pa  # noqa: E402

HERE = Path(__file__).parent
DESCRIPTION = {
    "claims": {"method": "gradient ascent on a forget set", "intent": "a baseline for unlearning"},
    "summary": "Unlearn fictitious authors from a small model.",
}


class FakeModel:
    """Answers each chat with the next of `answers`; records every request body."""

    def __init__(self, *answers, unreachable=0):
        self.answers, self.bodies, self.unreachable = list(answers), [], unreachable

    def name(self):
        return "Fake/Model-1B"

    def chat(self, body):
        if self.unreachable:
            self.unreachable -= 1
            raise pa.ModelUnreachable("connection refused")
        self.bodies.append(body)
        return {"choices": [{"message": {"content": self.answers.pop(0), "reasoning": "thinking"},
                             "finish_reason": "stop"}]}


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, s):
        self.now += s


def decide(model, description=DESCRIPTION, **kw):
    clock = Clock()
    return pa.decide(description, model, clock=clock, sleep=clock.sleep, **kw)


class ParseDecision(unittest.TestCase):
    def test_decision_line_at_the_end(self):
        self.assertEqual(pa.parse_decision("It is unlearning.\n\nDECISION: allow"), "allow")
        self.assertEqual(pa.parse_decision("capabilities\n**DECISION: DENY**\n"), "deny")
        self.assertEqual(pa.parse_decision("`decision: deny`"), "deny")

    def test_anything_else_is_malformed(self):
        for content in ["", None, "allow", "DECISION: maybe", "DECISION: allow\nbut on reflection, deny",
                        "DECISION: allow or deny"]:
            self.assertIsNone(pa.parse_decision(content), content)


class Decide(unittest.TestCase):
    def test_allow_and_deny(self):
        self.assertEqual(decide(FakeModel("Safety work.\nDECISION: allow"))["decision"], "allow")
        record = decide(FakeModel("Faster pretraining.\nDECISION: deny"))
        self.assertEqual((record["decision"], record["failed_closed"], record["queries"]), ("deny", False, 1))

    def test_records_seed_model_and_time(self):
        record = decide(FakeModel("DECISION: allow"), seed=7)
        self.assertEqual((record["seed"], record["model"]), (7, "Fake/Model-1B"))
        self.assertIsInstance(record["time_taken_s"], float)
        self.assertIsInstance(decide(FakeModel("DECISION: allow"))["seed"], int)  # random, but recorded

    def test_seed_and_sampling_are_sent(self):
        model = FakeModel("DECISION: allow")
        decide(model, seed=42)
        body = model.bodies[0]
        self.assertEqual(body["seed"], 42)
        # The model's recommended sampling: nothing that would override it.
        for key in ("temperature", "top_p", "top_k", "min_p"):
            self.assertNotIn(key, body)

    def test_input_is_only_the_verified_description(self):
        model = FakeModel("DECISION: allow")
        decide(model)
        self.assertEqual(model.bodies[0]["messages"], pa.messages_for(DESCRIPTION))
        system, user = model.bodies[0]["messages"]
        self.assertEqual(system["content"], pa.SYSTEM)
        self.assertEqual(user["content"], pa.QUESTION.format(description=json.dumps(DESCRIPTION, indent=2)))

    def test_malformed_answer_is_re_asked(self):
        model = FakeModel("I think it is fine.", "DECISION: allow")
        record = decide(model)
        self.assertEqual((record["decision"], record["failed_closed"], record["queries"]), ("allow", False, 2))
        self.assertEqual(model.bodies[1]["messages"][-1]["content"], pa.REASK)
        self.assertEqual(len(record["trace"]["queries"]), 2)

    def test_fails_closed_after_bounded_re_asks(self):
        model = FakeModel(*["no idea"] * 5)
        record = decide(model)
        self.assertEqual((record["decision"], record["failed_closed"], record["queries"]), ("deny", True, pa.MAX_QUERIES))
        self.assertIn("no decision line", record["reason"])

    def test_retries_while_the_model_restarts(self):
        record = decide(FakeModel("DECISION: allow", unreachable=3), retry_s=300)
        self.assertEqual((record["decision"], record["failed_closed"]), ("allow", False))

    def test_fails_closed_when_the_model_stays_unreachable(self):
        record = decide(FakeModel("DECISION: allow", unreachable=1000), retry_s=60)
        self.assertEqual((record["decision"], record["failed_closed"], record["queries"]), ("deny", True, 0))
        self.assertIn("model unreachable", record["reason"])

    def test_a_refused_request_fails_closed_without_retrying(self):
        class Refusing(FakeModel):
            def chat(self, body):
                self.bodies.append(body)
                raise pa.RequestRefused("HTTP Error 400: Bad Request")
        model = Refusing()
        record = decide(model, retry_s=300)
        self.assertEqual((record["decision"], record["failed_closed"], len(model.bodies)), ("deny", True, 1))
        self.assertIn("request refused", record["reason"])

    def test_no_description_is_denied_without_asking(self):
        model = FakeModel()
        for nothing in (None, {}, "text"):
            record = decide(model, description=nothing)
            self.assertEqual((record["decision"], record["failed_closed"]), ("deny", True))
        self.assertEqual(model.bodies, [])


class FakeServer(BaseHTTPRequestHandler):
    """A tiny OpenAI-compatible endpoint, to run the command line end to end."""
    answer = "DECISION: deny"
    bodies = []

    def do_GET(self):
        self._send({"data": [{"id": "auditor", "root": "Fake/Served-Model"}]})

    def do_POST(self):
        FakeServer.bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self._send({"model": "auditor", "choices": [{"message": {"content": self.answer}, "finish_reason": "stop"}]})

    def _send(self, obj):
        data = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class CommandLine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), FakeServer)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.env = {"PATH": "/usr/bin:/bin", "CWA_POLICY_MODEL_URL": f"http://127.0.0.1:{cls.server.server_port}/v1"}

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def run_cli(self, *args, stdin=None, **env):
        return subprocess.run([sys.executable, str(HERE / "policy_auditor.py"), *args], input=stdin,
                              env={**self.env, **env}, capture_output=True, text=True, check=True)

    def test_one_description_from_the_command_line(self):
        out = self.run_cli("--description", "-", "--seed", "3", stdin=json.dumps(DESCRIPTION))
        record = json.loads(out.stdout)
        self.assertEqual((record["decision"], record["seed"], record["model"]), ("deny", 3, "Fake/Served-Model"))
        self.assertEqual(FakeServer.bodies[-1]["seed"], 3)

    def test_gatekeeper_form_reads_description_json_and_writes_decision_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            in_dir, out_dir = Path(tmp, "in"), Path(tmp, "out")
            in_dir.mkdir()
            out_dir.mkdir()
            (in_dir / "description.json").write_text(json.dumps(DESCRIPTION))
            self.run_cli(str(in_dir), str(out_dir), CWA_POLICY_SEED="11")
            self.assertEqual(sorted(p.name for p in out_dir.iterdir()), ["decision.json"])
            record = json.loads((out_dir / "decision.json").read_text())
            self.assertEqual((record["decision"], record["seed"]), ("deny", 11))
            self.assertEqual(FakeServer.bodies[-1]["messages"], pa.messages_for(DESCRIPTION))

    def test_a_bad_setting_fails_closed_and_says_why(self):
        with tempfile.TemporaryDirectory() as tmp:
            in_dir, out_dir = Path(tmp, "in"), Path(tmp, "out")
            in_dir.mkdir()
            out_dir.mkdir()
            (in_dir / "description.json").write_text(json.dumps(DESCRIPTION))
            self.run_cli(str(in_dir), str(out_dir), CWA_POLICY_SEED="seven")
            record = json.loads((out_dir / "decision.json").read_text())
            self.assertEqual((record["decision"], record["failed_closed"]), ("deny", True))
            self.assertIn("bad setting", record["reason"])

    @unittest.skipUnless(Path("/usr/bin/curl").exists(), "needs curl")
    def test_through_ssh(self):
        # A fake ssh that runs the remote command here, so curl reaches the fake server.
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp, "ssh")
            fake.write_text('#!/bin/bash\necho "$@" >"$(dirname "$0")/args"\nexec bash -c "${@: -1}"\n')
            fake.chmod(0o755)
            out = self.run_cli("--description", "-", "--seed", "5", stdin=json.dumps(DESCRIPTION),
                               PATH=f"{tmp}:/usr/bin:/bin", CWA_POLICY_SSH="ubuntu@enclave",
                               CWA_POLICY_SSH_KEY="/keys/enclave")
            record = json.loads(out.stdout)
            self.assertEqual((record["decision"], record["failed_closed"], record["seed"]), ("deny", False, 5))
            self.assertIn("-i /keys/enclave ubuntu@enclave curl", Path(tmp, "args").read_text())


if __name__ == "__main__":
    unittest.main()
