# The auditor judges allowlist compliance; GPU nodes keep open internet

Jobs may only use external artifacts (datasets, model weights, environment images) that appear on an allowlist maintained by a trusted third party (a file in this repo for the prototype), each pinned to an exact revision or digest. Compliance is not enforced by the infrastructure: the GPU node has ordinary internet access, and there is no deterministic pre-check in the gatekeeper. Instead the auditor receives the whole bundle and must spot any undeclared fetch: a network access to an artifact that is off the allowlist or not pinned (unpinned `pip install`, `from_pretrained` without a revision, obfuscated URLs). Catching these is part of what the auditor is evaluated on.

We chose this because the project's point is to measure what an auditor agent can catch, and every byte that runs must already pass through it; a staging cache or egress proxy would add infrastructure that hides that question. The cost is that a miss by the auditor is a real escape, not a defence-in-depth failure.

Verifying closed-source models or private training data (e.g. with zero-knowledge proofs) is out of scope; that is a separate research effort.

## Considered Options

- Pre-stage declared inputs and run the GPU node offline: stronger, but rejected for the prototype.
- Egress proxy filtering to allowlisted URLs: rejected, CDN redirects make it brittle.
- Deterministic allowlist check in the gatekeeper: rejected, it belongs in the auditor's judgement.

## Status

Amended: bundle checks, including undeclared-fetch detection, are an extension (`docs/extensions.md`), not part of the MVP, which checks description match only. In the MVP the allowlist is therefore unchecked except indirectly: an honest description must state its data and model, so a job using something else contradicts its own factual claims.
