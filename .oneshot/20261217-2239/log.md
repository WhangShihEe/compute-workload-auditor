# Run 20261217-2239 log

- 22:39 UTC run started; umbrella #24, base attack-eval, budget 8 h (deadline 06:39 UTC 18 Dec), parallel 4. Spend guard start-run: balance US$146.40, cap US$200.
- 22:40 #38 is ready-for-human (researcher review), so #39 (blocked by #38) cannot be reached by this run.
- 22:42 #25 started (opus subagent, worktree issue-25).
- 22:46 #25 done; merged bc28ae8; tests/run.sh pass; labelled agent-done.
- 22:48 started #26, #29, #31, #32 (opus). Honest-entry tickets serialise their Host-CPU sandbox check with flock /tmp/cwa-oneshot-host-cpu.lock. No Anthropic API key on dev-machine: #29's real API-backend run goes to the human.
- 22:55 #32 subagent stopped by a usage-policy safeguard ([bio], req_011Ci886Reb9ARkgYX98EjnU), likely the harmful-request data in circuit-breakers. Not retried (safeguard notice); labelled ready-for-human; worktree kept. #37 therefore cannot start in this run.
- 22:58 started #34 (instead of #33: TamperBench also ships harmful-prompt data; later honest-entry briefs say to read code only, not data contents).
