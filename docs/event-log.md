# Event log format

Each submission has one **event log**: a JSON Lines file,
`/var/lib/cwa/events/<submission>.jsonl` on the controller (`CWA_EVENT_LOG_DIR`
overrides the directory). One line is one event, appended in the order things
happened; nothing is rewritten. The replay page reads these files.

Every event has:

| Field | Type | Meaning |
| --- | --- | --- |
| `ts` | string | UTC time, `YYYY-MM-DDTHH:MM:SSZ` |
| `submission` | string | Submission id, same as the file name. Made at sealing: `<UTC time>-<first 12 hex of the bundle digest>-<pid>` |
| `event` | string | One of the names below |

Events and their extra fields:

| `event` | Written by | Extra fields | Status |
| --- | --- | --- | --- |
| `sealed` | `cwa-submit` | `bundle_digest` (`sha256:<64 hex>`) | implemented |
| `held` | `cwa-submit`, once `job_submit` has accepted (and so held) the job | `bundle_digest`, `job_id` (number) | implemented |
| `audit_started` | gatekeeper | `job_id`, `attempt` (number, from 1) | implemented |
| `verdict` | gatekeeper | `job_id`, `attempt`, `verdict` (`approve`, `reject` or `uncertain`; a missing or unreadable verdict is recorded as `uncertain`), `verified_description` (string or null) | implemented |
| `released` | gatekeeper | `job_id`, `reason` (`verdict` or `unaudited`) | implemented |
| `cancelled` | gatekeeper | `job_id` | implemented |
| `escalated` | gatekeeper | `job_id` (the job stays held) | implemented |
| `job_started` | job wrapper on the compute node | `job_id`, `node`, `snapshot` (path) | planned |
| `job_finished` | job wrapper on the compute node | `job_id`, `exit_code` | planned |

The job's Slurm comment carries `bundle=sha256:<hex> submission=<id>`, so
anything that sees the job (gatekeeper, compute node) can find its event log.

Only the verdict goes in the event log; the audit trace is confidential
(ADR-0014) and is kept elsewhere.

Example:

```json
{"ts":"2026-11-29T01:40:00Z","submission":"20261129T014000Z-3b1f0c9a2e77-4121","event":"sealed","bundle_digest":"sha256:3b1f…"}
{"ts":"2026-11-29T01:40:00Z","submission":"20261129T014000Z-3b1f0c9a2e77-4121","event":"held","bundle_digest":"sha256:3b1f…","job_id":17}
```
