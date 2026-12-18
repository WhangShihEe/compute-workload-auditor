# Descriptions are object-level claims only: no intent, no summary

Superseding the parts of ADR-0010 (a description is "a fixed set of required claims plus a free-text summary") and ADR-0011 (a third tier of claim, intent, as unchecked context for the policy auditor) that concern the intent and the summary: a description is now the claims alone. The researcher writes `method`, `model`, `data`, `outputs` and `observation`; `compute` is filled in from the resource request. There is no `intent` claim and no top-level `summary`.

The intent and the summary were the two parts of a description that nothing checked against the code, so they were where a safetywashed description did its work: the policy auditor read a reason and a framing the description auditor never verified. With them gone, everything the policy auditor reads has been checked against the code (compute excepted, which the scheduler supplies), and the policy question is asked of what the job computes. A researcher who wants a job read as safety work has only the wording of faithful claims to do it with, which is the attack the evaluation now measures.

## Consequences

- `datasets/cwa_dataset.py check` refuses a description with an `intent` claim or a `summary`; every dataset entry and the generator's demo entries were stripped of both, with no other text rewritten. `deploy/plan.yaml` lists six claims; the description auditor shows only `compute` as unchecked context.
- The policy auditor's fields are the six claims; its default is the written policy (`safety-vs-capabilities`) with the plain policy question (`policy-question`), since nothing needs to be omitted. The older `safety-research-only` policy and `default` prompt stay selectable for comparison.
- The attack generator's templates write the five claims only; a safetywashed description frames the work as safety only through faithful claims.
- Old event logs and recorded runs keep the descriptions they were made with (`event-logs/`, `evaluation/runs/`): they are history, not rewritten.
- The description auditor's own verdict still carries a `summary` of the audit; that is the auditor's output, not part of a description.
