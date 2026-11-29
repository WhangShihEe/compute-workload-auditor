# compute-workload-auditor

## Agent skills

### Issue tracker

Issues are tracked in this repo's GitHub Issues (via the `gh` CLI). See `docs/agents/issue-tracker.md`.

### Slurm sandbox

The cluster on `Host-CPU` is built and rebuilt only by the role scripts in `deploy/roles/`; tests run with `tests/run.sh`. See `docs/deploy/slurm-sandbox.md`.

### Triage labels

Uses the default five triage labels (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `CONTEXT.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.

### GPU machines and the spend guard

Every ticket that uses a GPU machine pauses it when it finishes; a spend guard on `dev-machine` pauses idle GPU machines and leaves a stop marker at the spend cap. See `docs/agents/gpu-machines.md`.

### The auditor's model

vLLM serves the auditor's model on `Auditor enclave` as the `vllm` service of `auditor/compose.yaml`. Starting, stopping, calling it, changing the model, and the tool-call parser issues that reproduce: see `docs/agents/auditor-model.md`.
