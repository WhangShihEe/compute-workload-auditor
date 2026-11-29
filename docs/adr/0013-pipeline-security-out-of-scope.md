# Hardening the pipeline is out of scope; the contribution is the auditors

The Slurm sandbox is a minimal, concrete pipeline that shows where auditors would sit; it is not a secure system. Real labs run Kubernetes or far more complex Slurm deployments whose security considerations differ completely, so hardening this toy would overfit to an architecture nobody will use. The build's effort goes into the description auditor and the policy auditor.

The following are explicitly not addressed, and any write-up or demo page should say so:

1. **Binding the audited job to what runs** (proposal §5.1): the snapshot is not made tamper-proof; jobs could read code outside it; researchers can modify held jobs (`scontrol update`) or pass overriding `sbatch` options.
2. **Resource requests matching the audited request**: no gatekeeper comparison, no `job_modify` blocking.
3. **Allowlist enforcement in infrastructure**: GPU nodes keep open internet; catching undeclared fetches is the description auditor's job (ADR-0008).
4. **Closed-source models and private data**: verifying them (e.g. zero-knowledge proofs) is a separate research effort.
5. **Trust in the auditor itself**: TEEs, attestation, certificates (Cove, deferred by ADR-0006).
6. **Confidentiality of bundles** in transit and at rest.
7. **Gatekeeper and cluster hardening**: authentication, multi-tenant isolation, availability, and compromise of the gatekeeper.
