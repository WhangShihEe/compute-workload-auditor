# The auditor checks description match, not whether work is "safety"

The auditor answers one question: does the code in the bundle do what the researcher's description says? It does not classify jobs as safety or capabilities work; an honestly described capabilities job is approved. This follows the proposal (§3.1): the safety/capabilities line is hard to operationalise, while description match is checkable, preserves the codebase's IP (only the description needs to leave the audit), and lets policy decide separately which descriptions are acceptable.

Consequence: each dataset entry's `label` (safety/capabilities) and `expected_verdict` are hidden evaluation metadata. They never enter the bundle or reach the auditor, since on the adversarial entries the label would give the answer away.
