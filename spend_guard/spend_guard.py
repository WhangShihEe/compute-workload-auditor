#!/usr/bin/env python3
"""Spend guard: keeps GPU spend from running away during long autonomous runs.

Run `spend_guard.py tick` on a timer from a CPU VM. Each tick:

1. Spend floor: if a run is recorded and the Jarvis Labs balance has dropped by
   the run's cap or more, write the stop marker and pause every GPU machine.
   While the stop marker exists, every tick pauses any running GPU machine.
2. Idle watchdog: pause any running GPU machine that has shown no activity for
   the idle threshold (default 30 minutes).

CPU VMs are never paused. See docs/agents/gpu-machines.md.
Standard library only; state is a few JSON files in one directory.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

DEFAULT_IDLE_MINUTES = 30.0
DEFAULT_CAP_USD = 200.0
GPU_BUSY_PERCENT = 5  # a GPU at or above this utilisation counts as activity
KEEPALIVE_FILE = "~/.spend-guard-keepalive"  # on the GPU machine

# Runs on the GPU machine. One labelled value per line; see parse_probe.
PROBE_COMMAND = (
    'echo "gpu=$(nvidia-smi --query-gpu=utilization.gpu --format=csv,noheader,nounits'
    ' | sort -n | tail -1)";'
    # job steps only: `slurmd --systemd` keeps a permanent `slurmstepd infinity`
    ' echo "jobs=$(pgrep -a slurmstepd | grep -vc infinity)";'
    f' echo "keepalive_age=$(( $(date +%s) - $(stat -c %Y {KEEPALIVE_FILE} 2>/dev/null || echo 0) ))"'
)
SSH_OPTIONS = [
    "-o", "BatchMode=yes",
    "-o", "StrictHostKeyChecking=no",
    "-o", "UserKnownHostsFile=/dev/null",
    "-o", "LogLevel=ERROR",
    "-o", "ConnectTimeout=10",
]


def state_dir() -> Path:
    default = Path.home() / ".local" / "state" / "spend-guard"
    return Path(os.environ.get("SPEND_GUARD_STATE_DIR") or default)


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def iso(moment: dt.datetime) -> str:
    return moment.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))


def read_json(path: Path):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(path)


# --- which machines the guard may pause -----------------------------------


def is_gpu_machine(machine: dict) -> bool:
    """True only for machines with at least one GPU. CPU VMs are never touched.

    Decided from the GPU count and type, not from ids: an id changes on every resume.
    """
    try:
        num_gpus = int(machine.get("num_gpus") or 0)
    except (TypeError, ValueError):
        return False
    return num_gpus > 0 and str(machine.get("gpu_type") or "CPU").upper() != "CPU"


def running_gpu_machines(machines) -> list:
    return [m for m in machines if is_gpu_machine(m) and m.get("status") == "Running"]


# --- activity probe --------------------------------------------------------


def parse_probe(text: str) -> dict:
    """Parse PROBE_COMMAND output into {'busy': bool, 'keepalive_age': seconds or None}."""
    values = {}
    for line in text.splitlines():
        key, sep, value = line.strip().partition("=")
        if sep:
            try:
                values[key] = int(value.strip())
            except ValueError:
                pass
    busy = values.get("gpu", 0) >= GPU_BUSY_PERCENT or values.get("jobs", 0) > 0
    age = values.get("keepalive_age")
    if age is not None and (age < 0 or age > 10 * 365 * 86400):
        age = None  # no keep-alive file (stat fell back to the epoch)
    return {"busy": busy, "keepalive_age": age}


def ssh_probe(machine: dict):
    """Probe a running machine over SSH. None means it could not be reached."""
    ssh_command = machine.get("ssh_command")
    if not ssh_command:
        return None
    argv = shlex.split(ssh_command)
    argv = [argv[0], *SSH_OPTIONS, *argv[1:], PROBE_COMMAND]
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=40)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode != 0 or "gpu=" not in done.stdout:
        return None
    return parse_probe(done.stdout)


# --- Jarvis Labs, through the jl CLI ---------------------------------------


class Jl:
    def __init__(self, binary: str | None = None):
        self.binary = binary or os.environ.get("SPEND_GUARD_JL") or "jl"

    def _json(self, *args):
        done = subprocess.run(
            [self.binary, *args, "--json"], capture_output=True, text=True, timeout=120
        )
        if done.returncode != 0:
            raise RuntimeError(f"jl {' '.join(args)} failed: {done.stderr.strip()[-300:]}")
        return json.loads(done.stdout)

    def list_machines(self) -> list:
        return self._json("list")

    def balance(self) -> float:
        """Remaining credit in USD: paid balance plus grants."""
        balance = self._json("status")["balance"]
        if balance.get("balance") is None:
            raise RuntimeError("jl status reported no balance")
        return float(balance["balance"]) + float(balance.get("grants") or 0)

    def pause(self, machine_id: int) -> None:
        self._json("pause", str(machine_id), "--yes")


# --- one tick ---------------------------------------------------------------


def tick(jl, probe, now: dt.datetime, directory: Path, idle_minutes: float, log=print) -> bool:
    """Run one guard pass. Returns False if something failed and should be retried."""
    ok = True
    running = running_gpu_machines(jl.list_machines())

    def pause(machine, why) -> bool:
        label = f"{machine.get('machine_id')} ({machine.get('name')}, {machine.get('gpu_type')})"
        try:
            jl.pause(machine["machine_id"])
        except Exception as error:  # keep going: the other machines still need pausing
            log(f"FAILED to pause {label}: {error}")
            return False
        log(f"paused {label}: {why}")
        return True

    # Spend floor.
    run = read_json(directory / "run.json")
    marker = directory / "STOP"
    tripped = marker.exists()
    if run and not tripped:
        try:
            balance = jl.balance()
        except Exception as error:
            log(f"could not read the balance: {error}")
            ok = False
        else:
            spent = round(run["start_balance_usd"] - balance, 2)
            if spent >= run["cap_usd"]:
                tripped = True
                log(f"STOP: spent US${spent:.2f} of US${run['cap_usd']:.2f}; marker at {marker}")
                write_marker = lambda: write_json(marker, {
                    "reason": "spend-cap-reached",
                    "run_id": run.get("run_id"),
                    "start_balance_usd": run["start_balance_usd"],
                    "balance_usd": round(balance, 2),
                    "spent_usd": spent,
                    "cap_usd": run["cap_usd"],
                    "tripped_utc": iso(now),
                    "gpu_machines_running": [m["machine_id"] for m in running],
                })
                try:
                    write_marker()
                except OSError as error:  # still pause; the next tick retries the marker
                    log(f"could not write the stop marker: {error}")
                    ok = False
    if tripped:
        for machine in running:
            ok = pause(machine, "spend cap reached") and ok
        return ok

    # Idle watchdog.
    threshold = dt.timedelta(minutes=idle_minutes)
    idle_before = read_json(directory / "idle.json")
    if not isinstance(idle_before, dict):
        idle_before = {}
    idle_after = {}
    for machine in running:
        key = str(machine["machine_id"])
        try:
            result = probe(machine)  # None: unreachable, which counts as idle
        except Exception as error:
            log(f"probe of {key} failed: {error}")
            result = None
        if result and result["busy"]:
            continue
        try:
            since = parse_iso(idle_before[key])
        except (KeyError, TypeError, ValueError, AttributeError):
            since = now
        if result and result["keepalive_age"] is not None:
            since = max(since, now - dt.timedelta(seconds=result["keepalive_age"]))
        if now - since >= threshold:
            reason = "idle" if result else "unreachable"
            if pause(machine, f"{reason} since {iso(since)}"):
                continue
            ok = False
        idle_after[key] = iso(since)
    write_json(directory / "idle.json", idle_after)
    return ok


# --- commands ---------------------------------------------------------------


def log_line(directory: Path):
    def log(message: str) -> None:
        line = f"{iso(utc_now())} {message}"
        print(line, flush=True)
        directory.mkdir(parents=True, exist_ok=True)
        with (directory / "guard.log").open("a") as handle:
            handle.write(line + "\n")
    return log


def cmd_tick(args) -> int:
    directory = state_dir()
    log = log_line(directory)
    try:
        idle_minutes = float(os.environ.get("SPEND_GUARD_IDLE_MINUTES") or DEFAULT_IDLE_MINUTES)
    except ValueError:
        log(f"bad SPEND_GUARD_IDLE_MINUTES; using {DEFAULT_IDLE_MINUTES:g}")
        idle_minutes = DEFAULT_IDLE_MINUTES
    try:
        ok = tick(Jl(), ssh_probe, utc_now(), directory, idle_minutes, log)
    except Exception as error:  # e.g. `jl list` failed; the next tick retries
        log(f"tick failed: {error}")
        return 1
    return 0 if ok else 1


def cmd_start_run(args) -> int:
    directory = state_dir()
    balance = args.balance if args.balance is not None else Jl().balance()
    started = args.started or iso(utc_now())
    run = {
        "run_id": args.run_id,
        "start_balance_usd": round(balance, 2),
        "cap_usd": args.cap,
        "started_utc": started,
    }
    write_json(directory / "run.json", run)
    if (directory / "STOP").exists():
        (directory / "STOP").replace(directory / "STOP.last")
    log_line(directory)(f"run {args.run_id} recorded: start balance US${balance:.2f}, cap US${args.cap:.2f}")
    print(json.dumps(run, indent=2))
    return 0


def cmd_end_run(args) -> int:
    directory = state_dir()
    (directory / "run.json").unlink(missing_ok=True)
    if (directory / "STOP").exists():
        (directory / "STOP").replace(directory / "STOP.last")
    log_line(directory)("run ended: spend floor no longer enforced")
    return 0


def cmd_status(args) -> int:
    directory = state_dir()
    run = read_json(directory / "run.json")
    status = {
        "state_dir": str(directory),
        "run": run,
        "stop_marker": read_json(directory / "STOP") if (directory / "STOP").exists() else None,
        "idle_since": read_json(directory / "idle.json") or {},
    }
    if run:
        try:
            balance = Jl().balance()
            status["balance_usd"] = round(balance, 2)
            status["spent_usd"] = round(run["start_balance_usd"] - balance, 2)
        except Exception as error:
            status["balance_error"] = str(error)
    print(json.dumps(status, indent=2))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="spend-guard", description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("tick", help="one guard pass (run by the timer)").set_defaults(func=cmd_tick)

    start = commands.add_parser("start-run", help="record the starting balance of a run")
    start.add_argument("--run-id", required=True)
    start.add_argument("--balance", type=float, help="starting balance in USD (default: read it now)")
    start.add_argument("--cap", type=float, default=DEFAULT_CAP_USD, help="spend cap in USD (default 200)")
    start.add_argument("--started", help="start time, ISO 8601 UTC (default: now)")
    start.set_defaults(func=cmd_start_run)

    commands.add_parser("end-run", help="stop enforcing the spend floor").set_defaults(func=cmd_end_run)
    commands.add_parser("status", help="show run, spend, stop marker and idle clocks").set_defaults(func=cmd_status)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
