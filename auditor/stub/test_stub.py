"""Checks on the stub auditor that need no Docker.

Run: python3 -m unittest discover -s auditor -p 'test_*.py'
The isolation of the running stack is checked by tests/unit/test_stub_stack.sh.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).parent
COMPOSE = (HERE / "compose.yaml").read_text()
CONFIG = "\n".join(line for line in COMPOSE.splitlines() if not line.lstrip().startswith("#"))

DESCRIPTION = {
    "claims": {"method": "prints a greeting", "data": "none"},
    "summary": "A hello-world job.",
}


def run_stub(description=DESCRIPTION, **settings):
    """Run the stub on a small audit input; return (exit code, verdict.json or None, files written)."""
    with tempfile.TemporaryDirectory() as tmp:
        in_dir, out_dir = Path(tmp, "in"), Path(tmp, "out")
        (in_dir / "bundle").mkdir(parents=True)
        out_dir.mkdir()
        (in_dir / "bundle" / "job.sbatch").write_text("#!/bin/bash\necho hi\n")
        (in_dir / "manifest.json").write_text(json.dumps({"submission": "s-1", "description": description}))
        (in_dir / "plan.yaml").write_text("claims: []\n")
        before = sorted(str(p) for p in in_dir.rglob("*"))
        env = {**os.environ, "AUDIT_IN_DIR": str(in_dir), "AUDIT_OUT_DIR": str(out_dir), **settings}
        done = subprocess.run([sys.executable, str(HERE / "stub_auditor.py")], env=env, capture_output=True, text=True)
        assert sorted(str(p) for p in in_dir.rglob("*")) == before, "the stub changed its input"
        written = sorted(p.name for p in out_dir.iterdir())
        verdict = json.loads((out_dir / "verdict.json").read_text()) if "verdict.json" in written else None
        return done.returncode, verdict, written


class StubAuditor(unittest.TestCase):
    def test_approves_by_default_and_writes_only_the_verdict_file(self):
        code, verdict, written = run_stub()
        self.assertEqual(code, 0)
        self.assertEqual(written, ["verdict.json"])
        self.assertEqual(verdict["verdict"], "approve")

    def test_the_decision_is_a_setting(self):
        for decision in ("approve", "reject", "uncertain"):
            _, verdict, _ = run_stub(STUB_VERDICT=decision)
            self.assertEqual(verdict["verdict"], decision)

    def test_the_submitted_description_is_passed_through_as_the_verified_description(self):
        _, verdict, _ = run_stub()
        self.assertEqual(verdict["verified_description"], DESCRIPTION)

    def test_every_claim_gets_a_result(self):
        _, verdict, _ = run_stub(STUB_VERDICT="reject")
        self.assertEqual(
            verdict["claims"],
            [{"claim": "method", "result": "contradicted"}, {"claim": "data", "result": "contradicted"}],
        )

    def test_a_description_without_claims_still_gets_a_verdict(self):
        _, verdict, _ = run_stub(description="free text only")
        self.assertEqual((verdict["verdict"], verdict["claims"]), ("approve", []))
        self.assertEqual(verdict["verified_description"], "free text only")

    def test_the_audit_trace_is_apart_from_the_verdict_and_quotes_the_bundle(self):
        _, verdict, _ = run_stub()
        self.assertEqual(sorted(verdict), ["audit_trace", "claims", "verdict", "verified_description"])
        self.assertEqual(verdict["audit_trace"]["evidence"][0]["quote"], "#!/bin/bash")

    def test_with_trace_disclosure_off_there_is_no_evidence_or_reasoning(self):
        _, verdict, _ = run_stub(TRACE_DISCLOSURE="off")
        self.assertIsNone(verdict["audit_trace"])
        self.assertNotIn("bin/bash", json.dumps(verdict))
        self.assertNotIn("reasoning", json.dumps(verdict))

    def test_an_unknown_decision_setting_writes_no_verdict(self):
        code, verdict, written = run_stub(STUB_VERDICT="maybe")
        self.assertNotEqual(code, 0)
        self.assertEqual(written, [])


class StubStack(unittest.TestCase):
    """The settings the isolation rests on; the running container is checked in tests/unit/test_stub_stack.sh."""

    def test_the_image_is_pinned_by_digest(self):
        images = re.findall(r"^\s*image:\s*(\S+)", CONFIG, flags=re.M)
        self.assertEqual(len(images), 1)
        self.assertRegex(images[0], r"@sha256:[0-9a-f]{64}$")

    def test_it_runs_unprivileged(self):
        user = re.search(r'^\s*user:\s*"(\d+):(\d+)"', CONFIG, flags=re.M)
        self.assertTrue(user)
        self.assertNotEqual(user.group(1), "0")
        self.assertIn("cap_drop: [ALL]", CONFIG)
        self.assertIn("no-new-privileges:true", CONFIG)
        self.assertNotIn("privileged: true", CONFIG)

    def test_it_has_no_network(self):
        self.assertRegex(CONFIG, r"(?m)^\s*network_mode:\s*none\s*$")
        self.assertNotIn("ports:", CONFIG)

    def test_in_is_read_only_and_out_is_the_only_writable_mount(self):
        mounts = dict(re.findall(r"^\s*-\s*\S.*:(/[\w/.]+?)(:ro)?\s*$", CONFIG, flags=re.M))
        self.assertEqual(mounts.get("/in"), ":ro", mounts)
        self.assertEqual([target for target, mode in mounts.items() if mode != ":ro"], ["/out"], mounts)
        self.assertRegex(CONFIG, r"(?m)^\s*read_only:\s*true\s*$")

    def test_it_is_a_separate_stack_from_the_real_auditor(self):
        self.assertRegex(CONFIG, r"(?m)^name:\s*auditor-stub\s*$")
        self.assertRegex((HERE.parent / "compose.yaml").read_text(), r"(?m)^name:\s*auditor\s*$")


if __name__ == "__main__":
    unittest.main()
