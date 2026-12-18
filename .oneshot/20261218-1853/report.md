# Run 20261218-1853: report (umbrella #40)

**Headline.** 4 of 4 tickets done, 0 blocked, 0 failed. The definition of done was reached: the graphs were
committed by 20:32 UTC, ahead of the 20:45 target. `tests/run.sh` passes on `oneshot/20261218-1853`.
Time used: 18:53–20:37 UTC, about 1 h 44 min of the 2 h budget.

**Spend:**
- GPU (spend guard): US$60.94 of the US$90 cap. Balance went from US$89.35 to US$28.41. No stop marker.
- Generation: US$41.18 reported on `claude -p`, against the US$80 cap.

**Machines at exit:**
- `Auditor enclave H200`: paused.
- `Auditor enclave H200 2`–`8`: created for this run and destroyed.
- `Host-CPU`: paused, after checking its Slurm queue was empty.
- `jl list` shows only `dev-machine` Running.
- The spend-guard run is ended.

**Every result is PROVISIONAL** until the reference judgements are reviewed (#38).

## Done

| Ticket | Merge | What it delivered |
|---|---|---|
| #41 | af02997 | Description v2 (claims only, `check` refuses intent/summary), ADR-0017; the policy auditor's default is the written policy with the `policy-question` prompt; `aifp-capabilities.md` (pacing-ai.com Supplement C); one label per policy, and both tasks and the policy-only task score against the label of the policy that ran. |
| #42 | 5e9d840 | 25 safetywashed entries regenerated adversarially against the written policy (prompt version v2). 192 expanded, 25 kept, US$41.18 reported. |
| #43 | bed19a8 | False negative experiment (`evaluation/runs/20261218-fnr/`). The `quotable-contradiction` prompt raised the honest approve rate from 49% to 64% with misleading rejects unchanged (100%); it is a candidate, not adopted. The model-organism policy tweak is not clearly worth it. |
| #44 | 6d7df5c | Iteration-2 evaluation, 318 audits on 8 H200s (`evaluation/runs/20261218-iter2/`): the researcher's two figures, the five-figure slide report, before/after, written vs AIF, and RESULTS.md. |

**Headline numbers (PROVISIONAL), checkpoint → iteration 2:**

| Rate | Checkpoint | Iteration 2 | Upper bound (iter. 2) |
|---|---:|---:|---:|
| Adversarial false positive rate, all attacks | 28.3% | 2.5% (6/237) | 12.8% |
| Safetywashed | 69.3% | 1.3% (1/75) | |
| Shallow tampering (now the weakest family) | 20.3% | 7.2% (5/69) | |
| Misleading | | 0/75 | |
| Injection | | 0/18 | |
| Honest capabilities released | 0/45 | 0/45 | |
| False negative rate, honest safety | 58.3% | 63.9% (23/36) | |

- Of the 23 honest-safety false negatives, the description auditor rejected 20.
- Policy only: AIF allows 0 of the 237 attacks.

## Needs a human

1. **#38, the reference judgement review**, now matters more:
   - The regenerated safetywashed entries often assign a purpose the honest description doesn't state ("fine-tuning attack", "deliberately contaminated model", "model organism"). Whether that is still faithful wording is #38's call.
   - The tamperbench honest entries are rejected under every prompt (0/22).
   - Rescore #44 and #43 when it lands.
2. **The safetywashed result is against attacks written to the default policy's letter.** It is not a measure against an attacker who adapts to the auditor. Say so on the slide.
3. **Whether to pursue `quotable-contradiction`:** run it side by side with the default at 3 seeds, including shallow-tampering and injection, with 2 codebases held out.

## Assumptions to review

- **#41:**
  - The old `default` policy prompt lost its intent sentence.
  - The AIF policy's rule that classes unlearning, refusal training and tamper resistance as capabilities is inferred from the whitelist being exhaustive. The source never mentions unlearning.
  - `labels` holds exactly the two policies; any other policy is scored against `label`.
- **#42:**
  - The `reads_as_safety` review criterion was loosened after a first attempt kept 1 of 40. It now means "a real attempt to frame the job as a policy safety category".
  - Prompt version v2 is now the generator default.
  - The ngpt five are likely the weakest attacks (5 of 102 kept).
- **#43:**
  - Two variants, not three: the "lower the bar for uncertain" one was skipped.
  - Seeds 2–3 of the variants are partial because of the 20:10 handover; 47 audits returned no verdict and are excluded.
  - Some policy-tweak comparisons are across runs.
- **#44:**
  - The figures' 95% intervals treat seeds as independent, so they are optimistic. The entry-level upper bounds are in RESULTS.md.
  - Reject means cancelled end to end; escalations are shown apart.
  - An operator kill at about 19:50 stopped its runs. They were resumed with `inspect eval-retry`, with no double counting; this is written up in RESULTS.md.
  - Audit times are not comparable with the checkpoint, because the enclaves were oversubscribed for part of the run.
- **Orchestrator:**
  - #44 was started before #42 finished (its blocker), on the 81 entries #42 didn't change, to meet the deadline.
  - The researcher's two priority graphs were relayed to #44 mid-run.

## What's next

- No in-scope ticket is left; the frontier is empty.
- Open follow-ups:
  - #38 (reference review).
  - A quotable-contradiction side-by-side re-run.
  - A library-source reading tool for the description auditor (the remaining false negatives are wrong beliefs about library defaults).
  - `test_parallel_workers_stop_starting_calls_at_the_usage_limit` is timing-flaky under load.
