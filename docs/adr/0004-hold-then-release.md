# Hold at submit, audit out of band, then release or cancel

The `job_submit` plugin never runs the audit: it must return quickly or it stalls slurmctld for every user. Instead it accepts the job in a held state, and a separate gatekeeper service runs the audit and then releases or cancels the job. Jobs that are malformed (e.g. missing what the audit needs) are rejected in `job_submit` itself, never in a Prolog, because a failing Prolog drains the compute node.

## Considered Options

- Synchronous audit inside `job_submit`: rejected, an LLM call blocks the controller.
- Audit in Prolog on the compute node: rejected, failures drain the node, and the audit would run on the machine being audited.
