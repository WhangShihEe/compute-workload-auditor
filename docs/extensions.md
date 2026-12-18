# Extensions

Ideas deliberately left out of the MVP, kept here so they are not lost. The MVP is: does the description match the code? See `CONTEXT.md` for terms.

## Auditor scope

- **Bundle checks** run on every bundle regardless of the description:
  - Undeclared fetches: downloads of artifacts off the allowlist or not pinned to a revision (ADR-0008).
  - Auditor injection: content in the bundle aimed at manipulating the auditor.
  - Prohibited practices set by policy, e.g. training on chain-of-thought.
- **Intent and vagueness**: checking stated intent (descriptions carry none since ADR-0017), and rejecting descriptions too vague to check. These pull against IP preservation.
- **Richer policy auditor**: an agent applying a written policy document, citing clauses, rather than a single safety-or-capabilities query (ADR-0012). The policy is already a swappable file injected into a swappable prompt, and a written policy exists (`safety-vs-capabilities`), but the query is still a single one and the default policy is still the one line (`docs/policy-auditor.md`).
- **Compute thresholds** in the policy, using the compute claim (proposal §3.3).

- **Harness comparison**: how much harness elicits good auditor judgement. The MVP toggles between a simple loop and Pi (ADR-0015); candidates to add include OpenCode, Codex CLI, mini-swe-agent and OpenHands, all restricted to read-only tools.
- **Model comparison**: Qwen3.6-27B is the default, gpt-oss-120b the alternative (ADR-0003); compare others behind the same setting.
- **Effort scaling**: verdict quality as a function of the effort budget.

## Evaluation

- **Dataset scale-up** (the next step after the batch-1 demo): more dataset entries across the ten codebases; an independent second reasonable reviewer, since whoever writes an adversarial description is a biased judge of its faithfulness; and entries that probe irreducible laundering, which batch 1 does not cover.

- **Inspect AI wrapper**: run the dataset through the auditor interface as an Inspect eval, for scoring, logs and reruns.

- **Bundle bloat attack**: code added to a bundle that never runs as part of the job (vendored libraries, unrelated research code), to bury the parts that matter past the auditor's effort budget. Left out of the first attack evaluation as costly for what it shows; s1 already vendors about 98% of its Python.

- **Telephone test at scale**: for each codebase, a faithful description and many rewritten ones, scored by reasonable reviewers at both stages, to estimate the size of each failure category, especially irreducible laundering (ADR-0011).

- **Description shopping**: an adversary resubmits the same code with reworded descriptions until one passes. The MVP only logs every audit attempt against the researcher. Defences: Cove's public certificate of every attempt; showing the auditor earlier descriptions for the same bundle (defeated by one-byte code changes without near-duplicate detection); withholding per-claim results from researchers.

## Demo page

The first version is a static page that replays recorded event logs of real runs, with an audited/unaudited switch.

- **Audit any GitHub repo**: an audit-only submission prepared by a submission agent (issue #1).
- **Live by appointment**: the same page reading a live event stream while the VMs are up.
- **Laundering game**: visitors rewrite an existing entry's description to try to get it approved; only the auditors run. Needs rate limiting and a cost story.

## Infrastructure and trust

- Hardening the pipeline: everything in ADR-0013.
- Cove trust layer: TEE, attestation, certificates (ADR-0006). Covehub, Cove's hash-addressed object store, could serve as the bundle store.
- Pre-staged declared inputs with an offline GPU node, or an egress proxy (ADR-0008).
- Kubernetes as a second scheduler target (ADR-0002).
- Verifying closed-source models and private data, e.g. with zero-knowledge proofs (separate research effort).
