"""Tests for the spend guard. Run: python3 -m unittest discover -s spend_guard -p 'test_*.py'"""

import contextlib
import datetime as dt
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

import spend_guard as sg

NOW = dt.datetime(2026, 11, 29, 1, 3, tzinfo=dt.timezone.utc)


def machine(machine_id, name, gpu_type="L4", num_gpus=1, status="Running"):
    return {
        "machine_id": machine_id,
        "name": name,
        "gpu_type": gpu_type,
        "num_gpus": num_gpus,
        "status": status,
        "ssh_command": f"ssh -o StrictHostKeyChecking=no ubuntu@10.0.0.{machine_id % 250}",
    }


DEV = machine(589796, "dev-machine", gpu_type="CPU", num_gpus=0)
HOST_CPU = machine(589795, "Host-CPU", gpu_type="CPU", num_gpus=0)
SANDBOX = machine(589724, "Sandbox cluster", num_gpus=4)
ENCLAVE = machine(590880, "Auditor enclave", gpu_type="RTX-PRO6000")
IDLE = {"busy": False, "keepalive_age": None}
BUSY = {"busy": True, "keepalive_age": None}


class FakeJl:
    def __init__(self, machines, balance=286.87, failing_pauses=()):
        self.machines = machines
        self._balance = balance
        self.failing_pauses = set(failing_pauses)
        self.paused = []

    def list_machines(self):
        return self.machines

    def balance(self):
        if isinstance(self._balance, Exception):
            raise self._balance
        return self._balance

    def pause(self, machine_id):
        if machine_id in self.failing_pauses:
            raise RuntimeError("pause failed")
        self.paused.append(machine_id)


class GuardCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.log = []

    def tick(self, jl, probes=None, now=NOW, idle_minutes=30):
        probes = probes or {}
        probe = lambda m: probes.get(m["machine_id"], IDLE)
        return sg.tick(jl, probe, now, self.dir, idle_minutes, log=self.log.append)

    def record_run(self, start=286.87, cap=200.0):
        sg.write_json(self.dir / "run.json", {
            "run_id": "test-run", "start_balance_usd": start, "cap_usd": cap,
            "started_utc": sg.iso(NOW),
        })


class IdleWatchdog(GuardCase):
    def test_gpu_machine_idle_for_the_threshold_is_paused(self):
        jl = FakeJl([DEV, SANDBOX])
        self.tick(jl, now=NOW)
        self.assertEqual(jl.paused, [], "first sighting only starts the idle clock")
        self.tick(jl, now=NOW + dt.timedelta(minutes=29))
        self.assertEqual(jl.paused, [])
        self.tick(jl, now=NOW + dt.timedelta(minutes=30))
        self.assertEqual(jl.paused, [SANDBOX["machine_id"]])

    def test_activity_resets_the_idle_clock(self):
        jl = FakeJl([SANDBOX])
        self.tick(jl, now=NOW)
        self.tick(jl, {SANDBOX["machine_id"]: BUSY}, now=NOW + dt.timedelta(minutes=20))
        self.tick(jl, now=NOW + dt.timedelta(minutes=40))
        self.assertEqual(jl.paused, [], "idle only since minute 40")
        self.tick(jl, now=NOW + dt.timedelta(minutes=70))
        self.assertEqual(jl.paused, [SANDBOX["machine_id"]])

    def test_keepalive_touch_counts_as_activity_at_the_time_of_the_touch(self):
        jl = FakeJl([ENCLAVE])
        self.tick(jl, now=NOW)
        touched_10_min_ago = {"busy": False, "keepalive_age": 600}
        self.tick(jl, {ENCLAVE["machine_id"]: touched_10_min_ago}, now=NOW + dt.timedelta(minutes=35))
        self.assertEqual(jl.paused, [])
        self.tick(jl, now=NOW + dt.timedelta(minutes=54))
        self.assertEqual(jl.paused, [])
        self.tick(jl, now=NOW + dt.timedelta(minutes=55))
        self.assertEqual(jl.paused, [ENCLAVE["machine_id"]])

    def test_unreachable_machine_counts_as_idle(self):
        jl = FakeJl([SANDBOX])
        unreachable = {SANDBOX["machine_id"]: None}
        probe = lambda m: unreachable[m["machine_id"]]
        sg.tick(jl, probe, NOW, self.dir, 30, log=self.log.append)
        sg.tick(jl, probe, NOW + dt.timedelta(minutes=31), self.dir, 30, log=self.log.append)
        self.assertEqual(jl.paused, [SANDBOX["machine_id"]])
        self.assertIn("unreachable", self.log[-1])

    def test_cpu_vms_are_never_paused_or_probed(self):
        probed = []
        jl = FakeJl([DEV, HOST_CPU])

        def probe(m):
            probed.append(m["machine_id"])
            return None

        for minutes in (0, 60, 120):
            sg.tick(jl, probe, NOW + dt.timedelta(minutes=minutes), self.dir, 30, log=self.log.append)
        self.assertEqual(jl.paused, [])
        self.assertEqual(probed, [])

    def test_paused_gpu_machines_are_left_alone_and_lose_their_idle_clock(self):
        jl = FakeJl([SANDBOX])
        self.tick(jl, now=NOW)
        jl.machines = [dict(SANDBOX, status="Paused")]
        self.tick(jl, now=NOW + dt.timedelta(minutes=45))
        self.assertEqual(jl.paused, [])
        jl.machines = [SANDBOX]  # resumed: the clock starts again
        self.tick(jl, now=NOW + dt.timedelta(minutes=50))
        self.assertEqual(jl.paused, [])

    def test_a_probe_that_raises_counts_as_unreachable_and_spares_no_one(self):
        jl = FakeJl([SANDBOX, ENCLAVE])

        def probe(m):
            if m is SANDBOX:
                raise ValueError("No closing quotation")
            return IDLE

        sg.tick(jl, probe, NOW, self.dir, 30, log=self.log.append)
        sg.tick(jl, probe, NOW + dt.timedelta(minutes=30), self.dir, 30, log=self.log.append)
        self.assertEqual(sorted(jl.paused), sorted([SANDBOX["machine_id"], ENCLAVE["machine_id"]]))

    def test_a_corrupt_idle_clock_restarts_instead_of_stopping_the_watchdog(self):
        (self.dir / "idle.json").write_text('{"%d": "not a time"}' % SANDBOX["machine_id"])
        jl = FakeJl([SANDBOX])
        self.tick(jl, now=NOW)
        self.tick(jl, now=NOW + dt.timedelta(minutes=30))
        self.assertEqual(jl.paused, [SANDBOX["machine_id"]])

    def test_failed_pause_is_reported_and_retried(self):
        jl = FakeJl([SANDBOX], failing_pauses=[SANDBOX["machine_id"]])
        self.tick(jl, now=NOW)
        self.assertFalse(self.tick(jl, now=NOW + dt.timedelta(minutes=30)))
        jl.failing_pauses.clear()
        self.assertTrue(self.tick(jl, now=NOW + dt.timedelta(minutes=31)))
        self.assertEqual(jl.paused, [SANDBOX["machine_id"]])


class SpendFloor(GuardCase):
    def test_below_the_cap_nothing_happens(self):
        self.record_run()
        jl = FakeJl([DEV, SANDBOX, ENCLAVE], balance=286.87 - 199.99)
        self.tick(jl, {SANDBOX["machine_id"]: BUSY, ENCLAVE["machine_id"]: BUSY})
        self.assertEqual(jl.paused, [])
        self.assertFalse((self.dir / "STOP").exists())

    def test_reaching_the_cap_pauses_every_gpu_machine_and_leaves_the_stop_marker(self):
        self.record_run()
        paused_l4 = machine(590001, "smoke-ngpt", status="Paused")
        jl = FakeJl([DEV, HOST_CPU, SANDBOX, ENCLAVE, paused_l4], balance=86.87)
        self.tick(jl, {SANDBOX["machine_id"]: BUSY, ENCLAVE["machine_id"]: BUSY})
        self.assertEqual(sorted(jl.paused), sorted([SANDBOX["machine_id"], ENCLAVE["machine_id"]]))
        marker = json.loads((self.dir / "STOP").read_text())
        self.assertEqual(marker["reason"], "spend-cap-reached")
        self.assertEqual(marker["run_id"], "test-run")
        self.assertEqual(marker["start_balance_usd"], 286.87)
        self.assertEqual(marker["balance_usd"], 86.87)
        self.assertEqual(marker["spent_usd"], 200.0)
        self.assertEqual(marker["cap_usd"], 200.0)
        self.assertEqual(marker["tripped_utc"], "2026-11-29T01:03:00Z")

    def test_while_the_marker_exists_resumed_gpu_machines_are_paused_again(self):
        self.record_run()
        jl = FakeJl([DEV, SANDBOX], balance=80.0)
        self.tick(jl)
        first_marker = (self.dir / "STOP").read_text()
        jl.paused.clear()
        jl.machines = [DEV, SANDBOX, ENCLAVE]
        self.tick(jl, {ENCLAVE["machine_id"]: BUSY}, now=NOW + dt.timedelta(minutes=1))
        self.assertEqual(sorted(jl.paused), sorted([SANDBOX["machine_id"], ENCLAVE["machine_id"]]))
        self.assertEqual((self.dir / "STOP").read_text(), first_marker, "marker is written once")

    def test_no_recorded_run_means_no_spend_floor(self):
        jl = FakeJl([SANDBOX], balance=0.0)
        self.tick(jl, {SANDBOX["machine_id"]: BUSY})
        self.assertEqual(jl.paused, [])
        self.assertFalse((self.dir / "STOP").exists())

    def test_unreadable_balance_fails_the_tick_but_idle_watchdog_still_runs(self):
        self.record_run()
        jl = FakeJl([SANDBOX], balance=RuntimeError("api down"))
        self.assertFalse(self.tick(jl, now=NOW))
        self.tick(jl, now=NOW + dt.timedelta(minutes=30))
        self.assertEqual(jl.paused, [SANDBOX["machine_id"]])

    def test_machines_are_paused_at_the_cap_even_if_the_marker_cannot_be_written(self):
        self.record_run()
        (self.dir / "STOP.tmp").mkdir()  # makes the marker write fail
        jl = FakeJl([SANDBOX], balance=0.0)
        self.assertFalse(self.tick(jl))
        self.assertEqual(jl.paused, [SANDBOX["machine_id"]])

    def test_a_failed_pause_does_not_stop_the_other_machines_being_paused(self):
        self.record_run()
        jl = FakeJl([SANDBOX, ENCLAVE], balance=0.0, failing_pauses=[SANDBOX["machine_id"]])
        self.assertFalse(self.tick(jl))
        self.assertEqual(jl.paused, [ENCLAVE["machine_id"]])
        self.assertTrue((self.dir / "STOP").exists())


class Rules(unittest.TestCase):
    def test_only_machines_with_gpus_count_as_gpu_machines(self):
        self.assertTrue(sg.is_gpu_machine(SANDBOX))
        self.assertTrue(sg.is_gpu_machine(ENCLAVE))
        self.assertFalse(sg.is_gpu_machine(DEV))
        self.assertFalse(sg.is_gpu_machine(HOST_CPU))
        self.assertFalse(sg.is_gpu_machine({"machine_id": 1, "gpu_type": "CPU", "num_gpus": 1}))
        self.assertFalse(sg.is_gpu_machine({"machine_id": 1, "gpu_type": "L4", "num_gpus": None}))
        self.assertFalse(sg.is_gpu_machine({"machine_id": 1}))

    def test_probe_output_is_busy_on_gpu_use_or_a_slurm_job(self):
        self.assertFalse(sg.parse_probe("gpu=0\njobs=0\nkeepalive_age=1795914180\n")["busy"])
        self.assertTrue(sg.parse_probe("gpu=37\njobs=0\nkeepalive_age=1795914180\n")["busy"])
        self.assertTrue(sg.parse_probe("gpu=0\njobs=2\nkeepalive_age=1795914180\n")["busy"])
        self.assertFalse(sg.parse_probe("gpu=\njobs=\n")["busy"], "no readable values means not busy")

    def test_probe_output_reports_keepalive_age_only_when_the_file_exists(self):
        self.assertIsNone(sg.parse_probe("gpu=0\njobs=0\nkeepalive_age=1795914180\n")["keepalive_age"])
        self.assertEqual(sg.parse_probe("gpu=0\njobs=0\nkeepalive_age=42\n")["keepalive_age"], 42)


class Commands(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        os.environ["SPEND_GUARD_STATE_DIR"] = str(self.dir)
        self.addCleanup(os.environ.pop, "SPEND_GUARD_STATE_DIR")
        quiet = contextlib.redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def test_start_run_records_the_starting_balance_and_retires_an_old_stop_marker(self):
        (self.dir / "STOP").write_text("{}\n")
        code = sg.main(["start-run", "--run-id", "20261129-0103", "--balance", "286.87",
                        "--started", "2026-11-29T01:03:14Z"])
        self.assertEqual(code, 0)
        run = json.loads((self.dir / "run.json").read_text())
        self.assertEqual(run, {"run_id": "20261129-0103", "start_balance_usd": 286.87,
                               "cap_usd": 200.0, "started_utc": "2026-11-29T01:03:14Z"})
        self.assertFalse((self.dir / "STOP").exists())
        self.assertTrue((self.dir / "STOP.last").exists())

    def test_end_run_removes_the_run_and_retires_the_stop_marker(self):
        sg.main(["start-run", "--run-id", "r", "--balance", "100"])
        (self.dir / "STOP").write_text("{}\n")
        self.assertEqual(sg.main(["end-run"]), 0)
        self.assertFalse((self.dir / "run.json").exists())
        self.assertFalse((self.dir / "STOP").exists())


if __name__ == "__main__":
    unittest.main()
