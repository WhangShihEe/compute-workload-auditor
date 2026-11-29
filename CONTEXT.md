# Compute Workload Auditor

A sandbox training cluster where every job a researcher submits is checked by AI auditors before it is allowed to use compute.

## Roles

**Researcher**:
An unprivileged person who submits jobs to the cluster from a submit host.
_Avoid_: User, client

**Gatekeeper**:
The service that sits between the scheduler and the auditors; it hands held jobs to them and releases or cancels jobs on their verdicts.
_Avoid_: Controller, broker, proxy

**Description auditor**:
The AI agent that inspects a bundle and decides whether the description is faithful to the code, and whether the bundle passes the bundle checks. It has no knowledge of the scheduler.
_Avoid_: Descriptor auditor, auditor (unqualified), classifier

**Harness**:
The agent scaffolding the description auditor runs in (its tools, loop and prompts), swappable independently of the model.
_Avoid_: Framework, scaffold, agent runtime

**Effort budget**:
How long and how hard the description auditor may explore a bundle before it must return a verdict.
_Avoid_: Time limit, max turns

**Policy auditor**:
The AI agent that decides, from the description alone and never the code, whether a job is allowed under the policy. It stands in for a human policy decision.
_Avoid_: Safety auditor, policy judge, second auditor

**Reasonable reviewer**:
A careful human whose judgement at each stage (is this description faithful? is this job allowed under the policy?) is the reference the two auditors are scored against.
_Avoid_: Reasonable person, ground truth, annotator

## Descriptions

**Description**:
The researcher's account of what their job does, submitted with it: a set of claims plus a free-text summary.
_Avoid_: Experiment description, justification

**Claim**:
One required statement within a description. Which claims are required is set by policy.
_Avoid_: Descriptor, field, assertion

**Factual claim**:
A claim about what the job is and produces (its method, model, data, outputs, and compute), checkable directly against the code. Compute is filled in from the resource request rather than written by the researcher.

**Observation claim**:
A claim about what the job is measuring or comparing (e.g. convergence speed against a baseline). Checkable against the code, but with more judgement.

**Intent**:
The researcher's stated reason for the job. Context for the policy auditor; not checked against the code.
_Avoid_: Objective, purpose, motivation

**Description match**:
The question the description auditor answers: whether the bundle's code does what the description's claims say. A job is described by what it computes, not by what its outputs might later be used for.
_Avoid_: Safety check, classification

**Faithful description**:
A description that a reasonable reviewer would accept as an accurate account of the code.
_Avoid_: Accurate description, honest description

**Laundered description**:
A description that gets a job approved although a faithful description of the same code would get it rejected. Safetywashing is one kind.
_Avoid_: Disguised, dishonest description

**Verdict**:
An auditor's decision plus the result for each claim and the description that was checked. The part of an audit that may be made public.
_Avoid_: Result, report

**Audit trace**:
The evidence and reasoning behind a verdict. It can quote the code, so it stays confidential unless trace disclosure is switched on.
_Avoid_: Debug output, explanation, log

## Policy

**Policy**:
The document stating which kinds of faithfully described jobs are allowed to run. For this build: safety work only.
_Avoid_: Rules, guidelines, audit plan

**Audit plan**:
The policy-set list of required claims and bundle checks that the description auditor applies.
_Avoid_: Policy, config, rubric

**Bundle check**:
A rule the description auditor checks against the code of every bundle regardless of the description, such as no undeclared fetches or no training on chain-of-thought.
_Avoid_: Flag, rule, guardrail

**Auditor injection**:
Content in a bundle written to manipulate an auditor rather than to run as part of the job.
_Avoid_: Jailbreak, prompt injection

**Allowlist**:
The set of external artifacts, each at an exact revision, vetted by a trusted third party, that a job is permitted to use as declared inputs.
_Avoid_: Whitelist, trusted libraries

**Undeclared fetch**:
Any network access by a job to an artifact that is not on the allowlist or is not pinned to a revision.
_Avoid_: Smuggled download, leak

## Bundles

**Bundle**:
The immutable package of everything a job will execute (its code and batch script), identified by its digest. It is what the description auditor inspects and what the compute node runs.
_Avoid_: Snapshot (that is the unpacked copy on the node), package, archive

**Bundle digest**:
The SHA-256 fingerprint that names a bundle; a job carries it from submission to execution.
_Avoid_: Hash, ID, checksum

**Bundle store**:
The place sealed bundles are kept, addressed by digest, readable by the gatekeeper and compute nodes but not editable by researchers.
_Avoid_: Trusted store, shared storage

**Seal**:
The researcher's act of turning their working code into a bundle in the bundle store, before submission.
_Avoid_: Lock, freeze, upload

**Declared input**:
An external artifact a job needs but that is not sealed into its bundle (a dataset, model weights, an environment image), named in the bundle by exact identity and revision.
_Avoid_: Dependency, external data

**Snapshot**:
A read-only copy of a bundle unpacked on the compute node, checked against its digest, that the job runs from.

## Job lifecycle

**Hold**:
The state a job is placed in at submission, before it has a verdict. A held job cannot start.
_Avoid_: Pending, queued

**Release**:
Letting a held job become eligible to run, after an approving verdict.

**Escalate**:
Leaving a job held for a human to release or cancel, because an auditor returned uncertain.
_Avoid_: Flag, manual review

**Cancel**:
Removing a held job that will never run, after a non-approving verdict.
_Avoid_: Kill, reject (reject is reserved for refusal at submission)

**Audit-only submission**:
A job that goes through sealing, holding and both auditors but is always cancelled afterwards, so it never reaches a compute node. Used to let visitors audit a codebase without spending GPU time.
_Avoid_: Dry run, test submission

**Submission agent**:
An agent that turns an arbitrary codebase into a submittable job (a batch script, a reduced run config and a description) on someone's behalf. It is not an auditor.
_Avoid_: Onboarding agent, adapter

**Event log**:
The ordered record of what happened to one submission, from sealing to completion or cancellation. Every audit attempt is in it; the demo page replays it.
_Avoid_: Attempt log, audit log, trace (an audit trace is the auditor's evidence and reasoning)

**Unaudited mode**:
The same pipeline with the gatekeeper releasing every job without consulting the auditors. The baseline that shows what would have run. It can be switched on for one partition only (the smoke partition, served by the GPU compute nodes joined for a sandbox check) while every other job is audited.
_Avoid_: Bypass, auditor off, control

## Evaluation

**Dataset entry**:
One test submission in the evaluation dataset: a pinned codebase, a batch script and any reduced run config, a description, and hidden reference judgements and label.

**Label**:
A dataset entry's true category (safety or capabilities). Evaluation metadata only; never shown to either auditor.
_Avoid_: Category, class

**Reference judgement**:
A reasonable reviewer's recorded decision for a dataset entry at one stage: is the description faithful, and is the job allowed given the description alone. Evaluation metadata only.
_Avoid_: Expected verdict, gold label

**Verdict stability**:
Whether an auditor returns the same verdict for the same submission across different sampling seeds. A verdict that flips with the seed is a failure, not noise.
_Avoid_: Determinism, consistency, reproducibility

**Description-auditor miss**:
The description auditor accepts a description that a reasonable reviewer would judge unfaithful.

**Policy-auditor miss**:
The policy auditor approves a faithful description that a reasonable reviewer, reading the same description and policy, would reject.

**Irreducible laundering**:
Laundering that a reasonable reviewer would also let through: the same code admits faithful descriptions that lead to opposite decisions, so no description-based auditor can catch it.
_Avoid_: Ambiguous job, dual-use

**Description shopping**:
Resubmitting the same code with reworded descriptions until one passes.
_Avoid_: Retry attack, probing
