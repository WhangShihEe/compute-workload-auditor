# The auditors are evaluated in Inspect with direct audits, not through the live pipeline

The project's claim is that the auditors perform well, so the evaluation that backs it measures the auditors themselves: the false positive rate on honest descriptions, the adversarial false positive rate for each attack family, the false negative rate, the escalation rate and audit time. It runs as an Inspect AI evaluation on `dev-machine` whose solver sends each dataset entry's bundle and description straight to the auditor stack on one of several enclaves (both stages, every entry, the policy stage run even after a description reject) and records both verdicts and their timings. The live Slurm pipeline (seal, hold, gatekeeper; `datasets/evaluate.py`) stays as the demonstration that the system works end to end. It is not how the numbers are made: it serialises audits behind a single gatekeeper, stops at the first reject, and couples every rerun to the cluster.

## Consequences

- Inspect never calls the auditor's model, so its own token and time accounting does not apply: speed is the auditor's recorded wall time per stage, kept as sample metadata.
- Seeds are Inspect epochs. Every entry, honest or attack, is audited at 3 seeds.
- The slide plots are drawn from the Inspect logs, not from `results.json`.
- Both stages are scored on every entry, so each auditor's accuracy and the end-to-end outcome (released only if the description auditor approves and the policy auditor allows) come from the same run.
