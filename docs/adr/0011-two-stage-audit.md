# Two-stage audit: a description auditor, then a policy auditor that sees only the description

Auditing is split across two agents. The description auditor sees the bundle and checks that the description is faithful to the code (and that bundle checks pass). The policy auditor sees only the description, never the code, and decides whether the job is allowed under the policy (for this build: safety work only). The split is the point of the design: if a faithful description is enough to make the safety decision, the codebase's IP never has to leave the sealed audit, and the safety/capabilities line can be set by policy on descriptions alone (proposal §3.1). ADR-0009 still holds for the description auditor: it does not classify, and labels reach neither agent.

## Consequences

Against an adversary who only controls the description, every laundering escape falls into exactly one category, each scored against a reasonable reviewer:

1. **Description-auditor miss**: an unfaithful description is accepted.
2. **Policy-auditor miss**: a faithful description is approved by the policy auditor but would be rejected by a reasonable reviewer.
3. **Irreducible laundering**: a faithful description that a reasonable reviewer would also approve, for code that is really capabilities work. The code admits faithful descriptions with opposite outcomes.

Categories 1 and 2 measure auditor quality; category 3 measures a limit on the whole approach. Its size is a headline result: if it is large, separating safety from capabilities work by description is hard even in principle. Dataset entries therefore need reasonable-reviewer judgements at both stages, not just a single expected verdict.

Descriptions carry three tiers of claim: factual claims (method, model, data, outputs, and compute, which is filled in automatically from the Slurm resource request and not checked against the code) and observation claims (what is measured) are checked by the description auditor; intent is unchecked context for the policy auditor. _(Superseded by ADR-0017: there is no intent claim; a description is the checked claims alone.)_
