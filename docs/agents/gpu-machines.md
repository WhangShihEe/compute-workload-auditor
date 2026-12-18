# GPU machines and the spend guard

GPU machines cost money every minute they run (4× L4 about US$1.76/h, RTX Pro 6000 about US$2.20/h). `dev-machine` stays running at all times and is never paused. `Host-CPU` stays running for the whole of a working session (including an unattended run) and is paused when the session ends; resuming it changes its id and SSH host key (`ssh-keygen -R 10.0.0.3`), so re-run the rebuild check in `docs/deploy/slurm-sandbox.md` after a resume.

## The rule

**Every ticket that uses a GPU machine pauses it when it finishes, including when it fails.** Destroy machines you created for the ticket (smoke-run L4 VMs) unless a later ticket needs their disk. Before you report, run `jl list` and confirm no GPU machine you used is `Running`.

The spend guard is a backstop for forgotten machines, not a substitute for this rule.

## Resume, pause, create, destroy

```bash
set -a; . /home/ubuntu/compute-workload-auditor/.env; set +a   # JL_API_KEY; never print it
jl list                          # every machine with its id, status and SSH command
jl resume <id> --yes --json      # start a paused machine
jl pause <id> --yes              # stop GPU billing, keep the disk (takes about 25 s)
jl create --gpu L4 --vm --region IN2 --name <name> --yes --json   # a new 1x L4 VM
jl destroy <id> --yes            # delete for good
```

Things that will trip you up:

- **A machine's id and public IP change every time it is resumed.** `jl resume` prints the new id. Find machines by **name** (`jl list --json`), never by a remembered id, and re-read the SSH command after each resume.
- SSH comes up 30 to 60 seconds after the status says `Running`. Retry rather than fail.
- SSH keys registered with the account (`jl ssh-key list`; `dev-machine`'s key is one) are installed on a machine when it is created and again when it is resumed. A machine created before a key was registered needs one pause and resume to accept it.
- `jl exec <id> -- <command>` runs a command over the same SSH access.

## What the spend guard does

A timer on `dev-machine` runs `spend-guard tick` every minute (`spend_guard/spend_guard.py`, installed as `/usr/local/bin/spend-guard`). Each tick:

1. **Idle watchdog.** Any running GPU machine with no activity for 30 minutes is paused. Activity is any of: a GPU at 5% utilisation or more, a running Slurm job step (`slurmstepd`), or a fresh keep-alive touch. A machine the guard cannot reach over SSH counts as idle, so a machine nobody can log in to is paused after 30 minutes.
2. **Spend floor.** If the balance has fallen by the run's cap (US$200) since the recorded start of the run, the guard writes the stop marker and pauses every running GPU machine. While the marker exists, any GPU machine that is resumed is paused again within a minute.

If you need a GPU machine up without using the GPU for more than 30 minutes (a long download, a build), touch the keep-alive file **on that machine**; each touch buys 30 minutes from the time of the touch:

```bash
touch ~/.spend-guard-keepalive
```

Only machines with at least one GPU are ever paused or probed; the rule is the machine's GPU count and type from `jl list`, not a list of ids.

## The stop marker

Path on `dev-machine`: **`/home/ubuntu/.local/state/spend-guard/STOP`**

It exists only after the spend floor has been crossed. If it exists: start nothing new, do not resume GPU machines, wrap up and report. It is JSON:

```json
{
  "reason": "spend-cap-reached",
  "run_id": "20261129-0103",
  "start_balance_usd": 286.87,
  "balance_usd": 86.5,
  "spent_usd": 200.37,
  "cap_usd": 200.0,
  "tripped_utc": "2026-11-29T09:14:00Z",
  "gpu_machines_running": [590897]
}
```

`gpu_machines_running` lists the machines that were running when the floor was crossed (all of them are then paused).

Check from a script: `test -e /home/ubuntu/.local/state/spend-guard/STOP`.

## For the orchestrator of a run

```bash
spend-guard start-run --run-id <run-id>                 # reads the balance now (needs JL_API_KEY)
spend-guard start-run --run-id <run-id> --balance 286.87 --started 2026-11-29T01:03:14Z   # or state it
spend-guard status                                      # run, balance, spend so far, marker, idle clocks
spend-guard end-run                                     # when the run is over
```

- `start-run` writes the start of the run to `/home/ubuntu/.local/state/spend-guard/run.json` (`run_id`, `start_balance_usd`, `cap_usd`, `started_utc`). `--cap` defaults to 200. It retires any old stop marker to `STOP.last`.
- With no recorded run there is no spend floor; only the idle watchdog works.
- `end-run` removes `run.json` and retires the marker to `STOP.last`, so a human working after the run is not paused by an old cap. Read the marker before you call it.
- Spend is `start_balance_usd` minus the current balance (paid balance plus grants, from `jl status --json`).

## Operating the guard

- State and log: `/home/ubuntu/.local/state/spend-guard/` (`run.json`, `idle.json`, `STOP`, `guard.log`). Each pause is a line in `guard.log`; `journalctl -u spend-guard.service` has every tick.
- Install or update after editing the script: `spend_guard/install.sh` (needs sudo; reads `JL_API_KEY` from the main checkout's `.env`).
- Change the idle threshold: put `SPEND_GUARD_IDLE_MINUTES=<minutes>` in `/etc/spend-guard.conf`. No restart is needed.
- Switch it off: `sudo systemctl disable --now spend-guard.timer`.
- Tests: `python3 -m unittest discover -s spend_guard -p 'test_*.py'`.
