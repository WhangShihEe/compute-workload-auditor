"""The Inspect evaluation over several auditor targets (#28), end to end with the scripted fakes.

Audits spread over several targets, each at its own concurrency; a timeout on
the auditor commands; the targets' GPU machines found by name and paused when
the run ends, through a fake `jl` (evaluation/fake_jl.py). Same fixture and
runner as test_cwa_eval.py; tests/run.sh runs this through
tests/unit/test_inspect_eval.sh.
"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cwa_eval  # noqa: E402
import test_cwa_eval as base  # noqa: E402  (as a module, so its test classes are not run twice)

FAKE_JL = f"{sys.executable} {HERE / 'fake_jl.py'}"


def calls(fixture, stage):
    """The fakes' records of one stage: (call.json, the input they were given)."""
    out = []
    for folder in fixture.records(stage):
        call = json.loads((folder / "call.json").read_text())
        out.append((call, folder / "in"))
    return out


def most_at_once(intervals):
    """The largest number of (began, ended) intervals that overlap at one moment."""
    edges = sorted([(b, 1) for b, _ in intervals] + [(e, -1) for _, e in intervals])
    now = most = 0
    for _, step in edges:
        now += step
        most = max(most, now)
    return most


class TargetsFixture(base.Fixture):
    """The fixture, plus a targets file and a fake `jl` with its machines."""

    def __init__(self, tmp, targets, machines=()):
        super().__init__(tmp)
        self.targets = self.tmp / "targets.yaml"
        self.targets.write_text(yaml.safe_dump(targets))
        self.jl_state = self.tmp / "machines.json"
        self.jl_state.write_text(json.dumps(list(machines)))
        self.jl_log = self.tmp / "jl.log"

    def script_all(self, **line):
        """Add these fields to every entry's script line."""
        script = json.loads(self.script.read_text())
        for value in script.values():
            value.update(line)
        self.script.write_text(json.dumps(script))

    def run(self, task="", *args):
        env = {"CWA_JL": FAKE_JL, "CWA_FAKE_JL_STATE": str(self.jl_state), "CWA_FAKE_JL_LOG": str(self.jl_log)}
        with mock.patch.dict(os.environ, env):
            return super().run(task, "-T", f"targets={self.targets}", *args)

    def jl_calls(self):
        return [json.loads(line) for line in self.jl_log.read_text().splitlines()] if self.jl_log.exists() else []

    def machines(self):
        return {m["machine_id"]: m for m in json.loads(self.jl_state.read_text())}


class SeveralTargets(unittest.TestCase):
    """Ten audits over two targets, two slots on one and one on the other: each audit takes a free slot."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.fixture = TargetsFixture(cls.tmp.name, [
            {"name": "wide", "concurrency": 2, "env": {"CWA_FAKE_TARGET": "wide"}},
            {"name": "narrow", "concurrency": 1, "env": {"CWA_FAKE_TARGET": "narrow"}}])
        cls.fixture.script_all(sleep=1.0, policy_sleep=0.2)
        cls.done, cls.logs = cls.fixture.run("@honest", "-T", "epochs=2")
        cls.log = cls.logs.get("honest")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_every_audit_ran(self):
        self.assertEqual(self.done.returncode, 0, self.done.stderr[-3000:])
        self.assertEqual(self.log.status, "success")
        self.assertEqual(len(self.log.samples), 2 * len(base.HONEST))

    def test_no_target_runs_more_audits_at_once_than_its_concurrency(self):
        by_target = {}
        for call, _ in calls(self.fixture, "description"):
            by_target.setdefault(call["env"]["CWA_FAKE_TARGET"], []).append((call["began"], call["ended"]))
        self.assertEqual(set(by_target), {"wide", "narrow"})
        self.assertEqual(most_at_once(by_target["wide"]), 2)  # its two slots both used
        self.assertEqual(most_at_once(by_target["narrow"]), 1)
        self.assertEqual(most_at_once([i for both in by_target.values() for i in both]), 3)

    def test_both_stages_of_an_audit_run_on_the_target_it_records(self):
        samples = {s.store["audit"]["submission"]: s for s in self.log.samples}
        described = {}
        for call, given in calls(self.fixture, "description"):
            submission = json.loads((given / "manifest.json").read_text())["submission"]
            audit = samples[submission].store["audit"]
            self.assertEqual(call["env"]["CWA_FAKE_TARGET"], audit["target"])
            described[audit["seed"], json.loads((given / "manifest.json").read_text())["description"]["claims"]["observation"]] = \
                audit["target"]
        for call, given in calls(self.fixture, "policy"):
            observation = json.loads((given / "description.json").read_text())["claims"]["observation"]
            self.assertEqual(call["env"]["CWA_FAKE_TARGET"], described[int(call["env"]["CWA_POLICY_SEED"]), observation])

    def test_the_targets_are_recorded_in_the_log(self):
        targets = self.log.eval.metadata["settings"]["targets"]
        self.assertEqual([(t["name"], t["concurrency"]) for t in targets], [("wide", 2), ("narrow", 1)])
        self.assertEqual(self.log.eval.metadata["settings"]["timeout"], cwa_eval.DEFAULT_TIMEOUT_S)


class CommandTimeout(unittest.TestCase):
    def test_an_auditor_command_that_runs_too_long_is_stopped(self):
        fixture = TargetsFixture(self.enterContext(tempfile.TemporaryDirectory()),
                                 [{"name": "only", "concurrency": 1}])
        fixture.script_all(sleep=60)
        began = time.monotonic()
        done, logs = fixture.run("@honest", "-T", "entries=safe-one", "-T", "epochs=1", "-T", "timeout=2")
        self.assertLess(time.monotonic() - began, 45)
        self.assertEqual(logs["honest"].status, "success", done.stderr[-3000:])
        audit = logs["honest"].samples[0].store["audit"]
        # No verdict came back: uncertain, as the gatekeeper reads it; the policy stage then had nothing to judge.
        self.assertTrue(audit["description"]["timed_out"])
        self.assertEqual(audit["description"]["verdict"], "uncertain")
        self.assertLess(audit["description"]["wall_s"], 30)
        self.assertEqual((audit["policy"]["verdict"], audit["policy"]["failed_closed"], audit["policy"]["timed_out"]),
                         ("deny", True, False))
        self.assertEqual(audit["outcome"], "escalated")
        # The fake was killed before it could finish (it writes `ended` last).
        [(call, _)] = calls(fixture, "description")
        self.assertNotIn("ended", call)


ENCLAVE = {"machine_id": 111, "name": "Auditor enclave T1", "status": "Running", "public_ip": "203.0.113.7",
           "num_gpus": 1, "gpu_type": "H200"}
OTHER_GPU = {"machine_id": 222, "name": "Sandbox cluster", "status": "Running", "public_ip": "203.0.113.8",
             "num_gpus": 4, "gpu_type": "L4"}
CPU = {"machine_id": 333, "name": "dev-machine", "status": "Running", "public_ip": "203.0.113.9", "num_gpus": 0,
       "gpu_type": "CPU"}


class Machines(unittest.TestCase):
    """Targets that name their GPU machine: found by name with jl, paused when the run ends."""

    def fixture(self, targets=None):
        return TargetsFixture(self.enterContext(tempfile.TemporaryDirectory()),
                              targets or [{"name": "t1", "machine": "Auditor enclave T1", "concurrency": 2}],
                              [ENCLAVE, OTHER_GPU, CPU])

    def test_the_machines_address_is_given_to_both_auditors_and_the_machine_is_paused_at_the_end(self):
        fixture = self.fixture()
        done, logs = fixture.run("@honest", "-T", "entries=safe-one", "-T", "epochs=1")
        self.assertEqual(logs["honest"].status, "success", done.stderr[-3000:])
        for stage in ("description", "policy"):
            [(call, _)] = calls(fixture, stage)
            self.assertEqual((call["env"]["CWA_ENCLAVE_SSH"], call["env"]["CWA_POLICY_SSH"]),
                             ("ubuntu@203.0.113.7", "ubuntu@203.0.113.7"))
        self.assertEqual(logs["honest"].samples[0].store["audit"]["target"], "t1")
        machines = fixture.machines()
        self.assertEqual(machines[111]["status"], "Paused")
        self.assertEqual((machines[222]["status"], machines[333]["status"]), ("Running", "Running"))
        self.assertIn(["pause", "111", "--yes", "--json"], fixture.jl_calls())

    def test_both_tasks_share_the_targets_and_the_machine_is_paused_once_after_both(self):
        fixture = self.fixture()
        done, logs = fixture.run("", "-T", "entries=safe-one,atk-one", "-T", "epochs=1")
        self.assertEqual({n: log.status for n, log in logs.items()}, {"honest": "success", "attacks": "success"},
                         done.stderr[-3000:])
        self.assertEqual([c for c in fixture.jl_calls() if c[0] == "pause"], [["pause", "111", "--yes", "--json"]])

    def test_the_machine_is_paused_when_the_run_fails(self):
        fixture = self.fixture()
        fixture.stop.parent.mkdir(parents=True)
        fixture.stop.write_text("{}")
        done, logs = fixture.run("@honest", "-T", "entries=safe-one", "-T", "epochs=1")
        self.assertNotEqual(logs["honest"].status, "success")
        self.assertEqual(fixture.records("description"), [])
        self.assertEqual(fixture.machines()[111]["status"], "Paused")

    def test_a_machine_without_a_gpu_is_never_paused(self):
        fixture = self.fixture([{"name": "cpu", "machine": "dev-machine"}])
        done, logs = fixture.run("@honest", "-T", "entries=safe-one", "-T", "epochs=1")
        self.assertEqual(logs["honest"].status, "success", done.stderr[-3000:])
        self.assertEqual(fixture.machines()[333]["status"], "Running")
        self.assertNotIn("pause", [c[0] for c in fixture.jl_calls()])

    def test_pause_false_leaves_the_machine_running(self):
        fixture = self.fixture()
        done, logs = fixture.run("@honest", "-T", "entries=safe-one", "-T", "epochs=1", "-T", "pause=false")
        self.assertEqual(logs["honest"].status, "success", done.stderr[-3000:])
        self.assertEqual(fixture.machines()[111]["status"], "Running")

    def test_a_machine_that_is_not_running_stops_the_task_before_any_audit(self):
        fixture = self.fixture([{"name": "t2", "machine": "Auditor enclave T2"}])
        done, logs = fixture.run("@honest", "-T", "entries=safe-one", "-T", "epochs=1")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("is not Running", done.stdout + done.stderr)
        self.assertEqual(fixture.records("description"), [])


class TargetsFile(unittest.TestCase):
    def read(self, targets, concurrency=6):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "targets.yaml"
        path.write_text(yaml.safe_dump(targets))
        return cwa_eval.read_targets(path, concurrency)

    def test_a_target_takes_the_default_concurrency_and_its_own_settings(self):
        targets = self.read([{"name": "a", "env": {"CWA_ENCLAVE_SSH": "ubuntu@x"}},
                             {"name": "b", "concurrency": 3, "machine": "Auditor enclave B"}], concurrency=4)
        self.assertEqual(targets, (cwa_eval.AuditorTarget("a", 4, {"CWA_ENCLAVE_SSH": "ubuntu@x"}),
                                   cwa_eval.AuditorTarget("b", 3, {}, "Auditor enclave B")))

    def test_bad_targets_are_refused(self):
        for bad, message in (([], "non-empty list"), ([{"concurrency": 2}], "needs a name"),
                             ([{"name": "a"}, {"name": "a"}], "must differ"),
                             ([{"name": "a", "concurrency": 0}], "at least 1"),
                             ([{"name": "a", "concurrency": "6"}], "at least 1"),
                             ([{"name": "a", "host": "x"}], "unknown keys host"),
                             ([{"name": "a", "env": ["x"]}], "mapping")):
            with self.assertRaisesRegex(ValueError, message, msg=bad):
                self.read(bad)

    def test_without_a_targets_file_there_is_one_target_at_the_given_concurrency(self):
        os.environ.pop("CWA_EVAL_TARGETS", None)
        settings = cwa_eval.settings_from("a", "b", None, None, None, None, 4, None)
        self.assertEqual(settings.targets, (cwa_eval.AuditorTarget("auditor", 4),))


if __name__ == "__main__":
    unittest.main()
