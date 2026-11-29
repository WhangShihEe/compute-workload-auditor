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
