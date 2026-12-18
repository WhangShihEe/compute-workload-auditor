# compute-workload-auditor

## Agent skills

### Issue tracker

Issues are tracked in this repo's GitHub Issues (via the `gh` CLI). See `docs/agents/issue-tracker.md`.

### Slurm sandbox

The cluster on `Host-CPU` is built and rebuilt only by the role scripts in `deploy/roles/`; tests run with `tests/run.sh`. A GPU VM joins as a GPU compute node with `deploy/join-gpu-node.sh` and leaves with `deploy/remove-gpu-node.sh`; jobs sent to its `smoke` partition are released without an audit while every other job is still audited. See `docs/deploy/slurm-sandbox.md`.

### The pipeline

A job is sealed and submitted with `cwa-submit`, held by `job_submit`, audited by the gatekeeper (a timer on `Host-CPU`) through an auditor stack, then released, cancelled or escalated, and run from a read-only snapshot. Commands and settings: `docs/deploy/slurm-sandbox.md`. The gatekeeper-to-auditor file contract and the stub auditor: `docs/auditor-contract.md`. The event log format and the recorded event logs in `event-logs/`: `docs/event-log.md`.

### Triage labels

Uses the default five triage labels (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `CONTEXT.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.

### GPU machines and the spend guard

Every ticket that uses a GPU machine pauses it when it finishes; a spend guard on `dev-machine` pauses idle GPU machines and leaves a stop marker at the spend cap. See `docs/agents/gpu-machines.md`.

### The description auditor

The real description auditor is the `auditor` service of `auditor/compose.yaml` (code in `auditor/description_auditor/`), reached by the gatekeeper through `cwa-audit-enclave`; the audit plan is `deploy/plan.yaml`. How it decides, its settings (seed, effort budget, harness), auditing one entry with the real model, and switching a gatekeeper from the stub to it: see `docs/description-auditor.md`.

### The auditor's model

vLLM serves the auditor's model on `Auditor enclave` as the `vllm` service of `auditor/compose.yaml`. Starting, stopping, calling it, changing the model, and the tool-call parser issues that reproduce: see `docs/agents/auditor-model.md`.

### The evaluation dataset

`datasets/manifest.yaml` pins the repos and lists the dataset entries; each entry is a folder under `datasets/entries/`, built and submitted with `datasets/cwa_dataset.py`. An entry's `evaluation.yaml` (label, attack family, source entry and reference judgements) is hidden: it never goes into a bundle or to an auditor. See `docs/dataset-entries.md`.

### The attack generator

`datasets/cwa_generate.py` writes reviewed dataset entries from an honest entry: faithful rewordings (`reword`), attack entries of the four families (`attack`: safetywashed and misleading descriptions, and the code families shallow-tampering and injection, whose own bundle overlays must pass an equivalence check), and a no-call `preview`; brainstorm, expand, review, top up, resumable, with a spending cap. It runs on the Anthropic API (default) or on `claude -p` (a subscription) by the `backend` setting. Kept entries carry draft reference judgements for the researcher's review. See `docs/attack-generator.md`.

### The Inspect evaluation

The auditors are evaluated in Inspect AI (ADR-0016): `evaluation/cwa_eval.py` has two tasks, `honest` and `attacks`, that audit every entry at 3 seeds through both stages with auditor commands chosen by setting, and score the stages and the outcome. Its venv is `.venv/` from `evaluation/requirements.txt`; `evaluation/fake_auditor.py` is a scripted fake of both auditors. With the real auditors it spreads audits over one or more enclaves (a targets file, each with a concurrency) and pauses their GPU machines when the run ends. Settings, running it on up to 5 H200 enclaves, the log's contents, the metrics and the recorded runs (`evaluation/runs/`): see `docs/inspect-evaluation.md`. The batch-2 run's results, PROVISIONAL until #38 reviews the reference judgements: `evaluation/runs/20261218-batch2-h200/RESULTS.md`. The iteration-2 run (description v2, the written policy, regenerated safetywashed entries; PROVISIONAL): `evaluation/runs/20261218-iter2/RESULTS.md`. The policy auditor is evaluated alone by `evaluation/cwa_policy_eval.py@policy`; its policy and prompt are swappable files (`auditor/policy/policies/`, `auditor/policy/prompts/`; default the written policy `safety-vs-capabilities` with `policy-question`, also the AIF policy `aifp-capabilities`), and each entry carries one label per policy: see `docs/policy-auditor.md`.

### Replay page

`replay/` is a static page that replays the event logs under `event-logs/`. Exporting logs for it is adding files and index entries, never page code; tests are `tests/replay/run.sh`. See `docs/replay-page.md`.
