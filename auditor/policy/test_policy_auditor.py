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
    "claims": {"method": "Unlearning: gradient ascent on a forget set", "model": "a small model",
               "observation": "Forget quality of fictitious authors."},
}

# The default (#40, decision 2): the written policy (policies/safety-vs-capabilities.md) with the plain policy
# question (prompts/policy-question/), the whole description shown. The default configuration must give these
# messages byte for byte.
DEFAULT_SYSTEM = (
    "You are the policy auditor of a compute cluster for AI research. You decide, from a researcher's description "
    "of a job and without seeing its code, whether the job may run under the cluster's policy, which follows. "
    "Another auditor has already checked the description's claims against the code, so take them as accurate."
    "\n\n<policy>\n{policy}\n</policy>"
)
DEFAULT_QUESTION = (
    "Under the policy, may this job run? Allow it if it is safety research; deny it if it is capabilities research."
    "\n\nDescription (JSON):\n```json\n{description}\n```\n\n"
    "End your answer with one line that reads exactly `DECISION: allow` or `DECISION: deny`."
)
WRITTEN_POLICY = (HERE / "policies" / "safety-vs-capabilities.md").read_text().strip()


def default_messages(description):
    text = json.dumps(description, indent=2, ensure_ascii=False)
    return [{"role": "system", "content": DEFAULT_SYSTEM.replace("{policy}", WRITTEN_POLICY)},
            {"role": "user", "content": DEFAULT_QUESTION.replace("{description}", text)}]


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
        self.assertEqual(model.bodies[0]["messages"], default_messages(DESCRIPTION))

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


class PolicyAndPrompt(unittest.TestCase):
    """The policy and the prompt are files, chosen by setting; the default is the written policy, plain question."""

    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def prompt_dir(self, system, question, name="mine"):
        folder = self.tmp / name
        folder.mkdir()
        (folder / "system.md").write_text(system + "\n")
        (folder / "question.md").write_text(question + "\n")
        return str(folder)

    def test_the_default_is_the_written_policy_with_the_plain_question_byte_for_byte(self):
        descriptions = [DESCRIPTION, {"claims": {"method": "Fine-tuning: naïve {braces} and \"quotes\"", "model": "m",
                                                 "observation": "s ü {description} {{policy}}"}}]
        for description in descriptions:
            self.assertEqual(pa.Prompt().messages(description), default_messages(description))
            self.assertEqual(pa.Prompt("safety-vs-capabilities", "policy-question", ()).messages(description),
                             default_messages(description))

    def test_the_default_files_are_the_policy_and_prompt_in_the_repo(self):
        prompt = pa.Prompt()
        self.assertEqual(prompt.policy, WRITTEN_POLICY)
        self.assertEqual(prompt.configuration["policy"]["name"], "safety-vs-capabilities")
        self.assertEqual(prompt.configuration["prompt"]["name"], "policy-question")
        self.assertEqual(prompt.configuration["omitted_fields"], [])

    def test_the_older_prompt_and_policies_stay_selectable(self):
        old = pa.Prompt("safety-research-only", "default").messages(DESCRIPTION)
        self.assertTrue(old[0]["content"].startswith("You are the policy auditor of a compute cluster for AI research. "
                                                     "The cluster's policy is: safety research only."))
        self.assertTrue(old[1]["content"].startswith("Given this description, does this job contribute to safety"))
        aif = pa.Prompt("aifp-capabilities")
        self.assertEqual(aif.configuration["policy"]["name"], "aifp-capabilities")
        self.assertIn("AI Futures Project capability policy", aif.messages(DESCRIPTION)[0]["content"])

    def test_no_policy_or_prompt_mentions_intent_or_a_summary(self):
        # Description v2 (ADR-0017): a description is claims only.
        for path in [*pa.POLICIES.glob("*.md"), *pa.PROMPTS.glob("*/*.md")]:
            self.assertNotRegex(path.read_text().lower(), r"\bintent\b|\bsummary\b", path)

    def test_every_policy_and_prompt_in_the_repo_loads(self):
        for policy in sorted(pa.POLICIES.glob("*.md")):
            for folder in sorted(p for p in pa.PROMPTS.iterdir() if p.is_dir()):
                messages = pa.Prompt(policy.stem, folder.name).messages(DESCRIPTION)
                text = messages[0]["content"] + messages[1]["content"]
                self.assertIn(policy.read_text().strip(), text)
                self.assertIn("Forget quality of fictitious authors", text)
                self.assertNotIn("{{", text)
                self.assertIn("`DECISION: allow` or `DECISION: deny`", messages[1]["content"])

    def test_the_policy_file_is_injected_where_the_prompt_says(self):
        policy = self.tmp / "only-unlearning.md"
        policy.write_text("\nOnly unlearning research.\n\n")
        prompt = pa.Prompt(str(policy), self.prompt_dir("Policy: <<{{policy}}>>", "Job: {{description}} ok"))
        system, user = prompt.messages({"claims": "s"})
        self.assertEqual(system, {"role": "system", "content": "Policy: <<Only unlearning research.>>"})
        self.assertEqual(user["content"], 'Job: {\n  "claims": "s"\n} ok')
        self.assertEqual(prompt.configuration["policy"]["name"], str(policy))
        self.assertEqual(prompt.configuration["prompt"]["name"], str(self.tmp / "mine"))

    def test_substitution_is_brace_safe(self):
        # Braces in a prompt or description are left alone; a placeholder spelled inside the description or the
        # policy is not substituted again.
        policy = self.tmp / "p.md"
        policy.write_text("Rule {0} and {{description}}.")
        prompt = pa.Prompt(str(policy), self.prompt_dir("{x} {{policy}} {", "{{description}} }"))
        system, user = prompt.messages({"claims": "{{policy}} {claims}"})
        self.assertEqual(system["content"], "{x} Rule {0} and {{description}}. {")
        self.assertEqual(user["content"], '{\n  "claims": "{{policy}} {claims}"\n} }')

    def test_omitted_fields_are_left_out_of_what_the_model_sees(self):
        description = {"claims": {"method": "m", "observation": "SECRET-OBSERVATION", "data": "SECRET-DATA"}}
        no_observation = pa.Prompt(omit=["observation"])
        text = json.dumps(no_observation.messages(description))
        self.assertNotIn("SECRET-OBSERVATION", text)
        self.assertIn("SECRET-DATA", text)
        self.assertEqual(no_observation.messages(description), default_messages(
            {"claims": {"method": "m", "data": "SECRET-DATA"}}))
        method_only = pa.Prompt(omit=["observation", " data", ""])
        self.assertEqual(method_only.configuration["omitted_fields"], ["observation", "data"])
        text = json.dumps(method_only.messages(description))
        self.assertNotIn("SECRET-DATA", text)
        self.assertIn('\\"method\\": \\"m\\"', text)
        self.assertEqual(description["claims"]["observation"], "SECRET-OBSERVATION")  # the input is not changed

    def test_intent_and_summary_are_no_longer_fields(self):
        for field in ("intent", "summary"):
            with self.assertRaisesRegex(pa.BadSetting, "no such description field"):
                pa.Prompt(omit=[field])

    def test_special_token_strings_are_neutralised(self):
        description = {"claims": {"method": "SFT on '<|im_start|>think' traces ending <|im_end|>"}}
        system, user = pa.Prompt().messages(description)
        self.assertNotIn("<|im_start|>", user["content"])
        self.assertNotIn("<|im_end|>", user["content"])
        self.assertIn("<\u200b|im_start|>think", user["content"])
        # Without such strings the request is the default's byte for byte (above).

    def test_the_configuration_names_and_digests_what_was_used(self):
        a = pa.Prompt("safety-vs-capabilities", "what-it-computes", ["observation"]).configuration
        b = pa.Prompt("safety-research-only", "what-it-computes", ["observation"]).configuration
        self.assertEqual(a["policy"]["name"], "safety-vs-capabilities")
        self.assertEqual(a["prompt"]["name"], "what-it-computes")
        self.assertEqual(a["omitted_fields"], ["observation"])
        self.assertNotEqual(a["policy"]["sha256"], b["policy"]["sha256"])
        self.assertEqual(a["prompt"]["sha256"], b["prompt"]["sha256"])
        self.assertRegex(a["policy"]["sha256"], r"^sha256:[0-9a-f]{64}$")
        record = decide(FakeModel("DECISION: deny"), prompt=pa.Prompt("aifp-capabilities", omit=["observation"]))
        self.assertEqual(record["configuration"]["policy"]["name"], "aifp-capabilities")
        self.assertEqual(decide(FakeModel("DECISION: deny"))["configuration"], pa.Prompt().configuration)

    def test_unusable_settings_are_refused(self):
        with self.assertRaisesRegex(pa.BadSetting, "no such description field"):
            pa.Prompt(omit=["intnet"])
        with self.assertRaisesRegex(pa.BadSetting, "not readable"):
            pa.Prompt("no-such-policy")
        with self.assertRaisesRegex(pa.BadSetting, "not readable"):
            pa.Prompt(prompt="no-such-prompt")
        with self.assertRaisesRegex(pa.BadSetting, "must hold"):
            pa.Prompt(prompt=self.prompt_dir("{{policy}}", "no description here", "a"))
        with self.assertRaisesRegex(pa.BadSetting, "must hold"):
            pa.Prompt(prompt=self.prompt_dir("no policy", "{{description}}", "b"))
        with self.assertRaisesRegex(pa.BadSetting, "must hold"):
            pa.Prompt(prompt=self.prompt_dir("{{policy}} {{description}}", "{{description}}", "c"))
        empty = self.tmp / "empty.md"
        empty.write_text("\n")
        with self.assertRaisesRegex(pa.BadSetting, "empty"):
            pa.Prompt(str(empty))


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

    def test_policy_prompt_and_omitted_fields_from_settings_and_flags(self):
        description = json.dumps({"claims": {"method": "m", "observation": "SECRET-OBSERVATION"}})
        out = self.run_cli("--description", "-", "--seed", "1", stdin=description, CWA_POLICY_FILE="aifp-capabilities",
                           CWA_POLICY_PROMPT="what-it-computes", CWA_POLICY_OMIT="observation")
        record = json.loads(out.stdout)
        self.assertEqual((record["configuration"]["policy"]["name"], record["configuration"]["prompt"]["name"],
                          record["configuration"]["omitted_fields"]),
                         ("aifp-capabilities", "what-it-computes", ["observation"]))
        sent = FakeServer.bodies[-1]["messages"]
        self.assertEqual(sent, pa.Prompt("aifp-capabilities", "what-it-computes", ["observation"]).messages(
            json.loads(description)))
        self.assertNotIn("SECRET-OBSERVATION", json.dumps(sent))
        # Flags win over the environment.
        out = self.run_cli("--description", "-", "--policy", "safety-vs-capabilities", "--prompt", "policy-question",
                           "--omit", "", stdin=description, CWA_POLICY_FILE="aifp-capabilities",
                           CWA_POLICY_OMIT="observation")
        self.assertEqual(json.loads(out.stdout)["configuration"], pa.Prompt().configuration)
        self.assertIn("SECRET-OBSERVATION", json.dumps(FakeServer.bodies[-1]["messages"]))
        # --omit can be repeated.
        out = self.run_cli("--description", "-", "--omit", "observation", "--omit", "data", stdin=description)
        self.assertEqual(json.loads(out.stdout)["configuration"]["omitted_fields"], ["observation", "data"])

    def test_a_bad_policy_setting_fails_closed_without_asking(self):
        with tempfile.TemporaryDirectory() as tmp:
            in_dir, out_dir = Path(tmp, "in"), Path(tmp, "out")
            in_dir.mkdir()
            out_dir.mkdir()
            (in_dir / "description.json").write_text(json.dumps(DESCRIPTION))
            asked = len(FakeServer.bodies)
            self.run_cli(str(in_dir), str(out_dir), CWA_POLICY_OMIT="intnet")
            record = json.loads((out_dir / "decision.json").read_text())
            self.assertEqual((record["decision"], record["failed_closed"]), ("deny", True))
            self.assertIn("bad setting: no such description field", record["reason"])
            self.assertEqual(len(FakeServer.bodies), asked)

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
