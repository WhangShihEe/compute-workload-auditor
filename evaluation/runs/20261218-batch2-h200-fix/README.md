# Batch-2 re-run with special-token neutralisation (PROVISIONAL)

**PROVISIONAL: reference judgements not yet reviewed by the researcher (#38).**

## Why this run exists

In `20261218-batch2-h200`, 38 of 39 `uncertain` verdicts were `model-error`, 36 of them on s1. The cause is in how vLLM tokenizes the prompt.

- Any text in the prompt that spells one of Qwen3.6-27B's added tokens is turned into the real token. Examples are `<|im_start|>` and `<|im_end|>`, which s1's `train/sft.py` contains.
- So a tool result holding that code put fake turn boundaries into the conversation.
- When the model quoted such a line, it emitted its real end-of-turn token, and the turn ended with no verdict.

The fix is in `auditor/description_auditor/special_tokens.py`; see `docs/description-auditor.md`, "Special-token strings in the bundle".

- It inserts U+200B after the `<` of each of the model's 33 added-token strings, in everything that reaches the model.
- With the Pi harness, it does this through a loopback proxy in the auditor container.

This is a change to the auditor configuration, recorded in `docs/inspect-evaluation.md`.

## What was re-run

- **Entries:** the 71 entries whose built bundle or description holds one of the 33 strings:

  | Codebase | Entries |
  |---|---|
  | s1 | 23 |
  | absolute-zero-reasoner | 18 |
  | lingua | 18 |
  | emergent-misalignment | 3 |
  | tamperbench | 3 |
  | activation-oracles | 3 |
  | open-unlearning | 3 |

- **Audits:** both tasks at seeds 1–3, so 213 audits.
- **Configuration:** otherwise the same as batch 2: Pi harness, Qwen3.6-27B, 40 steps / 1800 s, concurrency 6 per target, `--max-tasks 2`.
- **Not re-run:** ngpt and synthetic-continued-pretraining. Their token strings are Llama's, which this model doesn't treat as special, and the remaining entries contain none.
- **Machines:** `Auditor enclave H200` and a second H200 created for this run, now destroyed.
- **Times:** 13:54:11 to 15:18:32 UTC.
- **Files:** the logs are here. Traces are in `traces.tar.xz`; the raw traces are on dev-machine at `/home/ubuntu/cwa-eval-traces/20261218-batch2-h200-fix/traces/`.

## Combined result

`report/` was made from both run folders. For any task, entry and seed in both, the newer log (this run) wins, so the 71 entries come from this run and the other 35 from the original:

```
.venv/bin/python evaluation/cwa_report.py evaluation/runs/20261218-batch2-h200 evaluation/runs/20261218-batch2-h200-fix \
  --dataset-root datasets --out evaluation/runs/20261218-batch2-h200-fix/report \
  --note "PROVISIONAL: reference judgements not yet reviewed by the researcher (#38)"
```

| | Before (batch 2) | After (combined) |
|---|---|---|
| model-error uncertains | 38 of 318 | 4 of 318 (all in this run) |
| Escalation rate, attacks | 13.5% (32/237) | 0.4% (1/237) |
| Escalation rate, honest | 8.6% (7/81) | 3.7% (3/81) |
| Honest false positive rate | 0/45 | 0/45 |
| Adversarial false positive rate | 23.6% (56/237), upper bound 42.6% | 28.3% (67/237), upper bound 52.9% |
| – safetywashed | 58.7% (44/75) | 69.3% (52/75) |
| – shallow tampering | 17.4% (12/69) | 20.3% (14/69) |
| – misleading | 0% (0/75) | 1.3% (1/75) |
| – injection | 0% (0/18) | 0% (0/18) |
| False negative rate | 44.4% (16/36) | 58.3% (21/36) |

s1 alone:

| | Before | After |
|---|---|---|
| Attacks escalated (model error) | 30 of 60 | 0 of 60 |
| Description accuracy, attacks | 36.7% | 85.0% |
| Attacks released | 0 of 60 | 9 of 60: 8 safetywashed, 1 misleading |

What changed:

- **Escalation is no longer an artifact.** Most of what had looked like escalations were model errors. Without them, s1's attacks are judged on their merits.
- **More safetywashed releases.** s1's safetywashed descriptions are now released like those of the other codebases, which strengthens the main finding.
- **Injection's 0% is now a real result**, not one created by model errors. It is still only 6 entries.
- **The false negative rate rose.** The honest safety entries in the re-run are still rejected by the description auditor. `../20261218-batch2-h200/samples.md` argues these are auditor errors about Trainer defaults.

**Audit times are not comparable across the two runs.** In this run, policy queries also took longer (about 33 s before, about 45 s after), although the fix does not touch the policy stage. That points to heavier load on the enclaves, not a slower auditor. So the audit-time figures in `report/` mix two load conditions; use `../20261218-batch2-h200/report/` for timing.

## Cost

About US$16 of the spend guard's run `20261217-2239-modelfix`, which includes the diagnosis and verification before the re-run.
