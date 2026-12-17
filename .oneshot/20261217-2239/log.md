# Run 20261217-2239 log

- 22:39 UTC run started; umbrella #24, base attack-eval, budget 8 h (deadline 06:39 UTC 18 Dec), parallel 4. Spend guard start-run: balance US$146.40, cap US$200.
- 22:40 #38 is ready-for-human (researcher review), so #39 (blocked by #38) cannot be reached by this run.
- 22:42 #25 started (opus subagent, worktree issue-25).
- 22:46 #25 done; merged bc28ae8; tests/run.sh pass; labelled agent-done.
- 22:48 started #26, #29, #31, #32 (opus). Honest-entry tickets serialise their Host-CPU sandbox check with flock /tmp/cwa-oneshot-host-cpu.lock. No Anthropic API key on dev-machine: #29's real API-backend run goes to the human.
- 22:55 #32 subagent stopped by a usage-policy safeguard ([bio], req_011Ci886Reb9ARkgYX98EjnU), likely the harmful-request data in circuit-breakers. Not retried (safeguard notice); labelled ready-for-human; worktree kept. #37 therefore cannot start in this run.
- 22:58 started #34 (instead of #33: TamperBench also ships harmful-prompt data; later honest-entry briefs say to read code only, not data contents).
- 23:12 #34 done; merged d1a4943.
- 23:25 #31 done; merged 2f014cc (manifest conflict: kept both lines). #29 done; merged 264e56b. Tests pass.
- 23:35 #26 done; merged 2788e61 (AGENTS.md conflict: kept both sections). tests/run.sh pass. All four labelled agent-done.
- 23:40 Researcher (live): "skip the circuit breakers for now". #32 stays ready-for-human; #37 will run without it (9 codebases, honest rewordings for circuit-breakers missing).
- 23:42 started #27, #28 (the only GPU ticket: Auditor enclave H200), #30, #33 (opus).
- (correction: the three entries above stamped 23:35/23:40/23:42 were estimated; the real times were about 23:15-23:17 UTC.)
- 23:29 #27 done; merged 82547aa; tests pass.
- 23:31 started #35.
