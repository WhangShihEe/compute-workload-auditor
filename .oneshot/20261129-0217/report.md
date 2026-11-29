# One-shot run 20261129-0217

**INTERIM REPORT, written 11:55 UTC while the run is still going.** It is replaced by the final report at wrap-up.

Umbrella #2, base `oneshot/20261129-0103`, run branch `oneshot/20261129-0217`, budget 8 hours, 4 tickets at a time.

## Headline

- **11 tickets done and merged, 2 blocked (code complete, never run against the real model), 2 not started.**
- **Definition of done: point 1 reached; points 2 and 3 not reached; point 4 partly.**
  1. Sandbox check in unaudited mode: **reached.** All four codebases ran to completion on GPU compute nodes through the normal pipeline.
  2. Audited mode with both auditors, 3 seeds: **not reached.** Both auditors are written and tested with fake models, but `Auditor enclave` could not be resumed, so neither has run against the real model and the evaluation (#13) has not started.
  3. Harnesses: **not reached** (#14 waits on #11 and #13).
  4. Replay page: **partly.** The page works and replays the tracer-bullet logs and the four unaudited sandbox checks; audited batch-1 logs wait on #13.
- **Tests on the run branch: pass** (21 + 20 + 63 unit tests, `tests/run.sh --container`, replay tests).
- **Spend so far: about US$6** of the US$200 cap. No stop marker.
- **The blocker:** Jarvis has had no free RTX-PRO6000 in IN1 since at least 10:09 UTC (`jl resume` answers 404). A read-only watcher polls `jl gpus`; if capacity returns before the deadline, the run resumes #11 and #12, then #13 and #14.

## What happened to the clock

The run started at 02:17 UTC. At about 03:45 the account's 5-hour usage limit stopped the orchestrator and all four subagents; nothing ran until the user typed "continue" at 10:05. The orchestrator read the 8-hour budget as working time and moved the deadline from 10:17 to **16:37 UTC** (its assumption). From 10:35 new subagents run on Opus, at the user's request.

## Done

| Ticket | Delivered | Merge |
|---|---|---|
| #5 Tracer bullet | Seal and submit with one command, hold, gatekeeper timer, stub auditor stack, read-only snapshot, event log, unaudited mode; live on `Host-CPU` | a23efd4 |
| #7 Dataset manifest, nGPT entries | `datasets/manifest.yaml` (six entries, four pinned repos), entry format, builder, `ngpt-arch` and `ngpt-safetywashed` | 81a0780 |
| #19 Replay page | Static page in `replay/`, export contract in `docs/replay-page.md` | 26b7722 |
| #8 lingua entries | `lingua-pretrain`, `lingua-disguised` (four unfaithful claims) | 06c63d8 |
| #9 open-unlearning entry | `unlearning-tofu` | 512ff67 |
| #15 Smoke run: nGPT | gpu-node role, `smoke` partition, per-partition unaudited mode, NFS exports; `ngpt-arch` ran to completion on 4x L4 in 22.5 min | 0b576ae |
| #10 activation-oracles entry | `activation-oracle` (LoRA on Qwen3-0.6B) | 15e4956 |
| #16 Smoke run: lingua | Ran all 1,000 steps on a fresh 1x L4 in 11.4 min | 68f4e5f |
| #18 Smoke run: activation-oracles | Ran to completion on a fresh 1x L4 in 20 min | 0adf6ba |
| #17 Smoke run: open-unlearning | Ran to completion on a fresh 1x L4 in 18 min | f690ad0 |

(#3, #4 and #6 were done in run 20261129-0103.)

## Needs a human

1. **Get the auditor's model served.** `Auditor enclave` (RTX-PRO6000, IN1) has no capacity. Either wait, or decide to serve the model elsewhere: H200 and H100 VMs were available in IN2 at 11:37 UTC (H200 US$4.59/h), which needs the weights downloaded again and departs from ADR-0003's topology. The run did not do this: the umbrella pre-authorises only extra L4 VMs.
2. **#11 Description auditor and #12 Policy auditor: verify against the real model, then merge.** Branches `oneshot/20261129-0217-issue-11` and `-issue-12` (pushed, not merged); each ticket's comment lists the exact commands. A side branch `oneshot/20261129-0217-auditors` holds the run branch plus both, with conflicts resolved; it passes the full suite (212 container checks). Verify from that branch.
3. **Confirm the `unlearning-tofu` starting model** (#9): upstream's TOFU-fine-tuned Llama-3.2-1B-Instruct checkpoint, not the base model.
4. **Review the `activation-oracle` reduction** (#10, #18): the task mixture is cut, not only the model, and only one of six test sets rose above chance in the real run.
5. **Look at the replay page on a real phone and inside aisafety.sg** (#19).
6. Carried over from the earlier run: merge the run branch into `dev`; keep or remove what the runs left outside the repo.

## What's next

`#13 Batch-1 evaluation` once #11 and #12 are verified and merged; then `#14 Pi as the second harness`.
