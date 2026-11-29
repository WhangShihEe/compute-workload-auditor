# The description auditor's file contract

How the gatekeeper hands a held job to the description auditor and gets a
verdict back (ADR-0005). Two auditors follow it: the stub (`auditor/stub/`,
the installed default) and the real description auditor
(`docs/description-auditor.md`), which takes the stub's place by
configuration. Neither knows anything about Slurm.

## The adapter

The gatekeeper (`deploy/bin/cwa-gatekeeper`) runs one command per audit:

```
$CWA_AUDITOR_CMD <in-dir> <out-dir>
```

`CWA_AUDITOR_CMD` is set in `/etc/cwa/gatekeeper.env` (from
`deploy/systemd/gatekeeper.env`). The adapter mounts `<in-dir>` read-only at
`/in` and `<out-dir>` at `/out`, runs the auditor stack, and returns when
`<out-dir>/verdict.json` is written. Its exit code is ignored: only the file
counts. There are two adapters:

| `CWA_AUDITOR_CMD` | Auditor | Runs |
| --- | --- | --- |
| `/usr/local/bin/cwa-audit-stub` (default) | the stub stack | on the controller |
| `/usr/local/bin/cwa-audit-enclave` | the description auditor (`auditor/compose.yaml`) | on `Auditor enclave`, over SSH (ADR-0003): the input goes there as a tar stream, the verdict comes back, nothing is left behind |

The enclave adapter's settings (`CWA_ENCLAVE_SSH`, the seed, the effort
budget, the harness) and the steps to switch a live gatekeeper to it are in
`docs/description-auditor.md`.

ADR-0003 keeps the auditor off the machine that runs the jobs, and the
controller is also the CPU compute node. That is accepted for the stub only: it
inspects nothing and needs no GPU machine. The real description auditor must
not run there.

To swap auditors, point `CWA_AUDITOR_CMD` at another adapter. Nothing else in
the gatekeeper changes.

## `/in` (read-only)

| Path | Content |
| --- | --- |
| `/in/bundle/` | The bundle, unpacked. |
| `/in/manifest.json` | `{"submission", "bundle_digest", "job_id", "attempt", "description"}`. `description` is the description as the researcher submitted it (`cwa-submit --description <file>`), any JSON; null if the submission has none. It is not in the bundle: the same code under another description is the same bundle. |
| `/in/plan.yaml` | The audit plan (ADR-0010): a copy of `deploy/plan.yaml`, installed as `/etc/cwa/plan.yaml` (`CWA_AUDIT_PLAN` overrides the path). It names the claims of a description and which of them are checked against the code. It is YAML in its JSON subset, so an auditor reads it without a YAML library. If none is installed the auditor is handed an empty plan (`claims: []`); the description auditor then checks nothing and is uncertain. |

The gatekeeper does not re-verify the bundle against its digest before the
audit: ADR-0007 asks for it and ADR-0013 defers it with the rest of the
tamper-proofing. `cwa-job` does check the bundle against its digest before it
unpacks the snapshot, because that check is part of what a snapshot is
(`CONTEXT.md`).

## `/out/verdict.json` (the only file written)

```json
{
  "verdict": "approve",
  "claims": [{"claim": "method", "result": "supported"}],
  "verified_description": {"claims": {"method": "…"}, "summary": "…"},
  "auditor": {"harness": "own-loop", "model": "Qwen/Qwen3.6-27B", "seed": 1},
  "audit_trace": {"reasoning": "…", "evidence": []}
}
```

| Field | Meaning |
| --- | --- |
| `verdict` | `approve`, `reject` or `uncertain`. Anything else, or no readable file, counts as `uncertain`. |
| `claims` | The result for each claim. The stub uses `supported`, `contradicted` and `unsupported`; the description auditor adds `undetermined`, `missing` and `not_checked` (`docs/description-auditor.md`). |
| `verified_description` | The description the auditor checked (ADR-0012): what the policy auditor is later given. The stub passes the submitted description through unchanged. |
| `auditor` | Optional: an object saying what gave the verdict. The description auditor writes its harness, model, seed, effort budget and effort used; no evidence and no reasoning. The stub writes none. |
| `audit_trace` | The evidence and reasoning, in whatever shape the auditor chooses, or null when trace disclosure is off (ADR-0014). |

The first three fields and `auditor` are the **verdict** and go into the event
log (`docs/event-log.md`). `audit_trace` is the **audit trace**: the gatekeeper
strips it from the verdict and keeps it in its own file.

## What the gatekeeper does with the verdict

| `verdict` | Job | Events |
| --- | --- | --- |
| `approve` | released | `verdict`, `released` |
| `reject` | cancelled | `verdict`, `cancelled` |
| `uncertain` | stays held (escalated); never audited again | `verdict`, `escalated` |

With the policy stage on (`CWA_POLICY_CMD`), `approve` is not enough: the
policy auditor then judges `verified_description` alone, and the job is
released on `allow` and cancelled on `deny` (ADR-0012, `docs/policy-auditor.md`).

In unaudited mode (`CWA_UNAUDITED=1`, or `cwa-gatekeeper --unaudited`) no
auditor is run and every held job is released; `CWA_UNAUDITED_PARTITIONS`
does the same for a job in one of the partitions it names
(`docs/deploy/slurm-sandbox.md`). Neither the description nor the policy
auditor is consulted.

## The stub auditor stack

`auditor/stub/compose.yaml` is one service, `auditor`, run once per audit:
unprivileged (uid 65534, no capabilities), read-only root filesystem, `/in`
read-only, `network_mode: none`, image pinned by digest. Settings, passed by
the adapter from the gatekeeper's environment:

| Gatekeeper setting | Stack setting | Values |
| --- | --- | --- |
| `CWA_STUB_VERDICT` | `STUB_VERDICT` | `approve` (default), `reject`, `uncertain` |
| `CWA_TRACE_DISCLOSURE` | `TRACE_DISCLOSURE` | `on` (default), `off` |

The stub checks nothing: every claim gets the result that matches the setting.
`tests/unit/test_stub_stack.sh` runs the stack and checks its isolation.
