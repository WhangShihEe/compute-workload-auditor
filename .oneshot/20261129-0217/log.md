# Run 20261129-0217 log (UTC)

- 02:17 run started; umbrella #2, base oneshot/20261129-0103 (1375010), budget 8h (deadline 10:17), parallel 4
- 02:18 spend guard run recorded: start balance US$285.70, cap US$200. Machines: dev-machine and Host-CPU running; Sandbox cluster and Auditor enclave paused. No stop marker
- 02:22 started #5 Tracer bullet (continuing from oneshot/20261129-0103-issue-5); it is the whole frontier
- 02:57 #5 Tracer bullet reported done; merged as a23efd4, full suite passes (21 + 20 unit tests, tests/run.sh --container), pushed. Host-CPU now runs the holding job_submit plugin, the gatekeeper timer (audited, stub approves) and the stub stack; bare sbatch is rejected there. No spend
- 03:03 started #7 Dataset manifest and #19 Replay page (the whole frontier; #8-#12, #15 wait on #7)
- 03:33 #7 Dataset manifest reported done; merged as 81a0780, full suite passes (now with the datasets suite, 34 tests), pushed. Gatekeeper fix applied on Host-CPU (release of a GPU job that stays queued). No spend
- 03:34 #19 Replay page reported done; merged as 26b7722 (AGENTS.md conflict with #7, both sections kept), full suite passes (tests/run.sh now runs 35 replay tests), pushed
- 03:42 started #8 lingua entries, #9 open-unlearning entry, #11 Description auditor, #15 Smoke run nGPT. Not issue order: #11 and #15 were taken ahead of #10 and #12 because they are the long poles (#11 gates #13/#14; #15 builds the gpu-node role that #16-#18 reuse). #10 and #12 start as slots free
- 03:42 rules for this wave: only #15 re-applies roles on live Host-CPU; #11 proves its pipeline acceptance in the container harness; enclave tickets do not pause the enclave themselves, the orchestrator does when none needs it
- 03:45 (about) all four subagents (#8, #9, #11, #15) were terminated by the account's 5-hour usage limit, a few minutes after starting; no commits on any of their branches. The orchestrator was halted too. The enclave and Sandbox cluster had been resumed and were later paused by the spend guard's idle watchdog
- 10:05 user typed "continue". State: no stop marker, both GPU machines Paused, spend US$4.04. Deadline moved from 10:17 to 16:37 (the 6h32m of the budget that was not used; orchestrator's reading of "continue", not stated by the user). Resuming the same four subagents in their worktrees
- 10:27 #8 The two lingua entries reported done; merged as 06c63d8, full suite passes (21 + 20 + 43 unit tests, container run), pushed. No gated artifact needed. Not run on a GPU (first real run is #16)
- 10:32 started #10 The activation-oracles entry in the freed slot; #9, #11, #15 still running; #12 next
- 10:35 user asked for Opus subagents from now on (to use less of the usage limit); applies to every new launch. #9, #10, #11, #15 keep running on the session model
- 10:41 #9 The open-unlearning entry reported done; merged as 512ff67, full suite passes (21 + 20 + 53 unit tests, container run), pushed. Llama-3.2-1B-Instruct now answers 200 with the .env token (licence appears accepted), so #17 is not blocked on it. Not run on a GPU
- 10:47 started #12 Policy auditor (Opus) in the freed slot; #10, #11, #15 still running
- 10:47 #15 Smoke run nGPT reported done; merged as 0b576ae, full suite passes, pushed. Sandbox cluster joined as a smoke-partition node, ngpt-arch ran to completion in 22.5 min in unaudited mode (per-partition switch), log exported to event-logs/smoke-ngpt. Sandbox cluster Paused (confirmed 10:44). gpu-node role, join/remove scripts and NFS exports now exist
- 10:53 started #16 Smoke run lingua (Opus), creating its own 1x L4 VM; #10, #11, #12 still running; #17 next
