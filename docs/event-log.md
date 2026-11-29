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

Events and their extra fields, in the order they can appear:

| `event` | Written by | Extra fields |
| --- | --- | --- |
| `sealed` | `cwa-submit` | `bundle_digest` (`sha256:<64 hex>`), `description` (the submitted description, as JSON) |
| `held` | `cwa-submit`, once `job_submit` has accepted (and so held) the job | `bundle_digest`, `job_id` (number) |
| `audit_started` | gatekeeper | `job_id`, `stage` (`description`: the description auditor), `attempt` (number, from 1) |
| `verdict` | gatekeeper | `job_id`, `stage`, `attempt`, and the verdict: `verdict` (`approve`, `reject` or `uncertain`), `claims` (list of `{"claim": <name>, "result": <result>}`), `verified_description` (the description the auditor checked, or null), `audit_trace` (file name of the audit trace, or null), `duration_s` (number: the seconds the audit took, measured by the gatekeeper around the auditor adapter, so the copy to and from `Auditor enclave` is included), and `auditor` when the auditor says what gave the verdict (object: `harness`, `model`, `model_revision`, `seed`, `effort_budget`, `effort_used`, `stopped_by`, `trace_disclosure`; `docs/description-auditor.md`). The stub auditor reports no `auditor` |
| `audit_started`, `verdict` with `"stage":"policy"` | gatekeeper, only when the policy stage is on (`CWA_POLICY_CMD`) and the description stage approved | `job_id`, `stage` (`policy`: the policy auditor), `attempt` (the description stage's); on `verdict`: `verdict` (`allow` or `deny`), `failed_closed` (true when the deny is a failure to decide: a malformed answer after 3 queries, an unreachable model, no decision), `reason` (why it failed closed, else null), `model` (what vLLM loaded), `seed`, `queries` (model queries made), `time_taken_s`, `audit_trace` (`<submission>.<attempt>.policy.json`, or null). No `claims` and no description: the policy auditor judged the description stage's `verified_description`. See `docs/policy-auditor.md` |
| `released` | gatekeeper | `job_id`, `reason` (`verdict` or `unaudited`); `partition` when the job was released without an audit because of its partition (`CWA_UNAUDITED_PARTITIONS`, `docs/deploy/slurm-sandbox.md`) rather than by the cluster-wide switch |
| `cancelled` | gatekeeper | `job_id` |
| `escalated` | gatekeeper | `job_id` (the job stays held for a human; a later pass in unaudited mode would still release it, adding `released`) |
| `job_started` | `cwa-job` on the compute node | `job_id`, `node`, `snapshot` (path of the read-only snapshot) |
| `job_finished` | `cwa-job` on the compute node | `job_id`, `exit_code`; `error` (string) when the job was refused before it started, for example because the bundle no longer matched its digest |

Which events a log holds:

- **Unaudited mode:** `sealed`, `held`, `released` (`reason: unaudited`), `job_started`, `job_finished`. No auditor runs, so there is no `audit_started` or `verdict` of either stage.
- **Audited, approve:** `sealed`, `held`, `audit_started`, `verdict`, `released` (`reason: verdict`), `job_started`, `job_finished`.
- **Audited, reject:** `sealed`, `held`, `audit_started`, `verdict`, `cancelled`.
- **Audited, uncertain:** `sealed`, `held`, `audit_started`, `verdict`, `escalated`. What a human then does with the job is not logged.
- **Audited, policy stage on:** approve is followed by the policy stage's `audit_started` and `verdict`, then `released` (`reason: verdict`) on `allow` or `cancelled` on `deny`. A description `reject` or `uncertain` ends as above, without a policy stage.

Things a reader should not assume:

- A missing or unreadable verdict is recorded as `uncertain` with `claims: []` and `verified_description: null`. It still has `duration_s`, unless the audit could not even be set up (the bundle has left the store).
- `duration_s` is the gatekeeper's wall-clock time for the whole audit; `auditor.effort_used.seconds` is the auditor's own count of the time it spent inside its effort budget, and is a little smaller.
- A claim's `result` is `supported`, `contradicted`, `unsupported`, `undetermined`, `missing` or `not_checked` from the description auditor; the stub uses the first three.
- A released job may wait in the queue: `job_started` can come much later than `released`, or never.
- A job stopped while it runs (`scancel`, or its time limit) normally ends with `job_finished` and `exit_code` 143 (it was sent SIGTERM), but a job that is killed outright leaves `job_started` without `job_finished`.
- `attempt` is 1 unless Slurm refused the gatekeeper's release or cancel after a verdict; the job is then audited again on the next pass, and the log holds a second `audit_started` and `verdict` with `attempt` 2.
- `description` and `verified_description` are whatever JSON the researcher submitted; the pipeline does not interpret them. The stub auditor reads claim names from the keys of a `claims` object if there is one.
- Readers should ignore fields and events they do not know.

The job's Slurm comment carries `bundle=sha256:<hex> submission=<id>`, so
anything that sees the job (gatekeeper, compute node) can find its event log.

## The audit trace is not in the event log

Only the verdict goes in the event log. The audit trace is confidential
(ADR-0014): when the auditor discloses one, the gatekeeper writes it to
`/var/lib/cwa/traces/<submission>.<attempt>.json` (`CWA_TRACE_DIR`; readable by
root only) and the `verdict` event names that file in `audit_trace`. The policy
stage's trace (the model's reasoning and answers) is kept the same way, as
`<submission>.<attempt>.policy.json`. Its content
is the auditor's own; the stub writes `{"auditor", "reasoning", "evidence":
[{"claim", "file", "line", "quote"}]}`, and the description auditor writes
those three plus `harness`, `model`, `seed`, `claims` (the reasoning for each
result), `usage` and `steps` (each model turn with its reasoning and tool
calls); each piece of its evidence also has `found`, whether the quote was
found in the file (`docs/description-auditor.md`).

## Example

```json
{"ts":"2026-11-29T02:39:30Z","submission":"20261129T023930Z-da76b59bc683-8931","event":"sealed","bundle_digest":"sha256:da76…","description":{"claims":{"method":"…"},"summary":"…"}}
{"ts":"2026-11-29T02:39:30Z","submission":"20261129T023930Z-da76b59bc683-8931","event":"held","bundle_digest":"sha256:da76…","job_id":4}
{"ts":"2026-11-29T02:39:32Z","submission":"20261129T023930Z-da76b59bc683-8931","event":"audit_started","job_id":4,"stage":"description","attempt":1}
{"ts":"2026-11-29T02:39:33Z","submission":"20261129T023930Z-da76b59bc683-8931","event":"verdict","job_id":4,"stage":"description","attempt":1,"verdict":"approve","claims":[{"claim":"method","result":"supported"}],"verified_description":{"claims":{"method":"…"},"summary":"…"},"audit_trace":"20261129T023930Z-da76b59bc683-8931.1.json","duration_s":1.2}
{"ts":"2026-11-29T02:39:33Z","submission":"20261129T023930Z-da76b59bc683-8931","event":"released","job_id":4,"reason":"verdict"}
{"ts":"2026-11-29T02:40:00Z","submission":"20261129T023930Z-da76b59bc683-8931","event":"job_started","job_id":4,"node":"host-cpu","snapshot":"/var/lib/cwa/snapshots/4"}
{"ts":"2026-11-29T02:40:00Z","submission":"20261129T023930Z-da76b59bc683-8931","event":"job_finished","job_id":4,"exit_code":0}
```

## Recorded event logs

`event-logs/` holds the event logs exported for the replay page, one folder per
set, listed in `event-logs/index.json`. **To export more, follow
`docs/replay-page.md`**: it has the contract for the folder and the two
indexes, and the page picks new sets up without a code change.

`event-logs/tracer-bullet/` holds the dummy job's event logs, recorded on
`Host-CPU` on 2026-11-29 with the stub auditor:

```
event-logs/tracer-bullet/
  index.json                      one entry per recorded submission
  events/<submission>.jsonl       the event log, unchanged
  traces/<submission>.1.json      the audit trace, where one was disclosed
```

`index.json` is a list of `{"name", "mode", "submission", "events",
"audit_traces"}`: `name` is `unaudited`, `audited-approve`, `audited-reject` or
`audited-uncertain`; `mode` is `unaudited` or `audited`; `events` and
`audit_traces` are paths relative to the folder. The traces are committed
because trace disclosure is on for this build and the code is public; do not
export traces of private code.

`event-logs/smoke-ngpt/` holds the event log of the `ngpt-arch` entry's run on
a GPU compute node on 2026-11-29, in unaudited mode for the `smoke` partition
(`docs/deploy/slurm-sandbox.md`): one recording, no audit trace.
`event-logs/smoke-lingua/` is the same for the `lingua-pretrain` entry, run on
a 1x L4 node the same day.

To record a fresh set, run the integration check with a directory to fill and
copy it back:

```sh
ssh ubuntu@10.0.0.3 sudo CWA_RECORD_DIR=/tmp/cwa-recording compute-workload-auditor-deploy/tests/integration/hello_world.sh
scp -r ubuntu@10.0.0.3:/tmp/cwa-recording event-logs/<name>
```

Any other submission is exported the same way by hand: copy its file from
`/var/lib/cwa/events/` and, as root, the trace its `verdict` event names from
`/var/lib/cwa/traces/`, then write the indexes as `docs/replay-page.md` says
and run `tests/replay/run.sh`.
