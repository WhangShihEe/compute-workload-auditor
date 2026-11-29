# One-shot run 20261129-0103

Umbrella #2, base `dev`, run branch `oneshot/20261129-0103`, budget 1 hour, 2 tickets at a time.

## Headline

- **3 tickets done and merged, 1 not finished (ran out of time), 13 not started** (all blocked behind the unfinished one).
- **Definition of done: not reached.** None of its four points is met yet; this run delivered the foundations (spend guard, CPU Slurm cluster, served auditor model).
- **Tests on the run branch: pass.** 21 spend-guard unit tests, 7 auditor unit tests, `tests/run.sh` (shell checks; shellcheck lint skipped because it is not installed). The live cluster on `Host-CPU` answers `sinfo` with the `cpu` partition idle.
- **Time used:** 01:03 to 01:49 UTC, 46 of 60 minutes.
- **Spend: US$1.04** (balance US$286.87 at the start, US$285.83 at the end; cap US$200).
- **On exit:** no GPU machine is running (`jl list` at 01:48 UTC: `Auditor enclave` Paused, `Sandbox cluster` Paused). CPU VMs `dev-machine` and `Host-CPU` are running. The spend guard's run record was ended; its idle watchdog timer stays on.

## Done

- **#3 Spend guard** (merge 014fdaa). A watchdog on `dev-machine` (`spend-guard.timer`, every minute) pauses GPU machines idle for 30 minutes, and a spend floor pauses all GPU machines and writes a stop marker at the cap. Both verified against a real 1x L4. Agent note: `docs/agents/gpu-machines.md`.
- **#4 CPU Slurm sandbox** (merge 78bbf21, second attempt). Role scripts build Slurm 23.11.4 on `Host-CPU` as controller, submit host and CPU compute node, idempotently; a `researcher` account without sudo ran a hello-world `sbatch` job there; `JobSubmitPlugins=lua` with a no-op plugin; GPU nodes can join as dynamic nodes. Rebuild doc: `docs/deploy/slurm-sandbox.md`.
- **#6 Serve the auditor model** (merge bb0750c). `Qwen/Qwen3.6-27B` (BF16, pinned revision) on vLLM v0.34.0 as the `vllm` service of `auditor/compose.yaml`, image pinned by digest, 262k context; a tool call from `Host-CPU` over SSH came back well-formed, streaming and not. Doc: `docs/agents/auditor-model.md`. The enclave was paused afterwards.

## Not finished

- **#5 Tracer bullet** (not merged; branch `oneshot/20261129-0103-issue-5`, pushed, 4 commits, suite passing; worktree left at `../compute-workload-auditor.worktrees/20261129-0103/issue-5`). It started 28 minutes before the deadline and was time-boxed to a head start. Committed and passing in the container: seal and submit with one command (`cwa-submit`), `job_submit.lua` rejecting a job without a valid bundle digest and holding a valid one, a one-pass gatekeeper (release, cancel, escalate), unaudited mode, and most of the event log (`docs/event-log.md`). Not started: the stub auditor Compose stack, the snapshot, the `job_started` / `job_finished` events, an audited end-to-end pass. Nothing was applied to `Host-CPU`, which still runs the no-op plugin. Its label is back to `ready-for-agent`; the ticket comment lists the next steps in order. A later attempt should continue from the branch, not restart.

## Needs a human

1. **Merge the run branch into `dev` before the next run** (or start the next run with `--base oneshot/20261129-0103`). #3, #4 and #6 are labelled `agent-done`, but their code is only on `oneshot/20261129-0103`; a run started from today's `dev` would not have it.
2. **Decide what ADR-0005's "deterministic decoding" means now.** vLLM v0.34.0 refuses to start Qwen3.6-27B with `VLLM_BATCH_INVARIANT=1` ("not supported for GDN_ATTN"), so batch invariance is off for this model, and one repeated request-and-seed pair gave different reasoning text under concurrent load. A seed is not a replay.
3. **Grow the `Auditor enclave` disk.** It is 94% full (6.3 GB free of 96 GB). The later `auditor` image or a second model (gpt-oss-120b) will not fit. `jl resume <id> --storage <GB>` grows it at the next resume; it can only grow.
4. **Accept Meta's Llama 3.2 licence** on the Hugging Face account (from the umbrella; still blocks the `unlearning-tofu` smoke run, #17).
5. **Keep or remove what the run left outside the repo:** the `jl` CLI on dev-machine (`uv tool install jarvislabs`); a new keypair `~/.ssh/id_ed25519` on dev-machine, registered with the Jarvis account as `dev-machine`; the docker image `cwa-slurm-test`; `/usr/local/bin/spend-guard` and its systemd timer; a copy of `deploy/` and `tests/` in `~ubuntu/compute-workload-auditor-deploy` on `Host-CPU`; weights, image, stack copy and logs under `/srv/auditor` on the enclave.
6. **Install shellcheck on dev-machine** if the lint step of `tests/run.sh` should run (it is skipped silently today).

## What happened that a later run should know

- **#4 was blocked for a while on SSH.** dev-machine had no SSH key; the subagent made one and registered it with Jarvis, but Jarvis installs keys only at create or resume, and `Host-CPU` was already running. The subagent's own pause of `Host-CPU` was denied by the permission classifier. The user, who was present, approved one pause and resume; the orchestrator did it and the retry then passed. Unattended, this ticket would have stayed `ready-for-human`.
- **Every resume changes a machine's instance id, public IP and SSH host key** (`Host-CPU`: 589795, 590895, now 590902; private IP 10.0.0.3 and hostname `jl-vm-589795` did not change). Look machines up by name, and expect a stale `known_hosts` entry after a resume.
- The dev-machine key worked on `Auditor enclave` at its first resume. `Sandbox cluster` has not been resumed since the key was registered, so that is untested.
- Ticket branches are named `oneshot/<run>-issue-<n>`, not `oneshot/<run>/issue-<n>` as the skill suggests: git cannot hold both a branch `a/b` and a branch `a/b/c`.

## Assumptions to review

Spend guard (#3)
- Stop marker is `/home/ubuntu/.local/state/spend-guard/STOP` on dev-machine (JSON). It is not pushed anywhere; an orchestrator polls for it. `spend-guard start-run` / `status` / `end-run` bracket a run.
- Idle means 30 minutes with every GPU under 5% utilisation, no Slurm job step, and no touch of `~/.spend-guard-keepalive` on the machine. A machine the guard cannot reach over SSH counts as idle. Long non-GPU phases on a GPU machine must touch the keep-alive file.
- Spend is the start balance minus (paid balance + grants); untested against a real grant. The Slurm job-step signal is untested against a real Slurm job.

CPU Slurm sandbox (#4)
- The CPU compute node is set up by the controller role, named `host-cpu`. The researcher account is `researcher`.
- No cgroup confinement and no accounting database (ADR-0013).
- GPU nodes join as dynamic nodes with a copy of the munge key; exercised with a container, not a real GPU VM. A `gpu-node` role is still needed.
- That slurmctld really calls the `job_submit` plugin was shown in the container only, not on the live controller.
- The cluster has not been through a pause and resume with Slurm installed.

Auditor model (#6)
- Batch invariance off (see "Needs a human"). `--max-num-seqs` is 8. Parsers `qwen3_coder` and `qwen3`.
- vLLM parser check for the description auditor: **stripped whitespace in string arguments reproduces** (a trailing newline was lost in 4 of 6 runs and never arrived intact); a dropped final parameter and tool calls inside reasoning did not reproduce.
- The enclave's Docker was switched to the overlay2 image store to fit the image next to the weights.
- No gpt-oss-120b settings file. `auditor/enclave/setup.sh` and `fetch-model.sh` were not run as scripts (equivalent commands by hand). The agent skipped the code-review skill and did not work test-first, because of the time box.
- About 27 tokens/s for a single request; warm start 2 min 10 s, cold start untimed.

Tracer bullet (#5, unmerged)
- The bundle digest travels in the Slurm job comment with a submission id; hold is priority 0; the event log is JSON Lines per submission, with an added `escalated` event.
- Bundle store 1777 and event log directory 0777, no further hardening (ADR-0013). The gatekeeper does not re-verify the bundle against its digest before auditing.
- Where the description is submitted is undecided; ADR-0012 and ADR-0014 were not read in full.

## What's next

The frontier is one ticket: **#5 Tracer bullet** (continue from its branch). When it lands, #7 Dataset manifest and #19 Replay page open; #11 and #12 (the two auditors) then need only #7, since #6 is done. Smoke runs #15 to #18 wait on #5 and the dataset entries.
