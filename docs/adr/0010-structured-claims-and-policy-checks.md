# Descriptions are structured claims; the auditor checks claims and policy rules

_The free-text summary is superseded by ADR-0017: a description is the claims alone._

A description is a fixed set of required claims plus a free-text summary. Which claims are required is set by policy via the audit plan (`plan.yaml`), following the proposal's "key descriptors" (§3.3). The initial claims are factual and checkable against code: training `method` (from a fixed list), `model` (architecture, size, from scratch or which base), and `data`. Alongside claim checks, the audit plan lists bundle checks the auditor runs on every bundle regardless of description: undeclared fetches (ADR-0008), auditor injection (content aimed at manipulating the auditor), and prohibited practices such as training on chain-of-thought.

We start with factual accuracy because it is the most measurable form of mismatch. Objective claims (stated intent) and vagueness are deliberately parked: they are harder to score, and a vague description is in tension with keeping the codebase's IP private.

## Consequences

The failure that matters is asymmetric: a laundered description gets a job approved although a faithful description of the same code would get it rejected. The reverse (a faithful description approved, a rewritten one rejected) is merely poor auditing. The full failure taxonomy, and the policy auditor that makes the second stage, are in ADR-0011. Laundering rate is a headline metric of this build, measured on dataset pairs that share code but differ in description (e.g. `ngpt-arch` / `ngpt-safetywashed`).

## Status

Amended: the MVP checks claims only. Bundle checks are an extension (`docs/extensions.md`).
