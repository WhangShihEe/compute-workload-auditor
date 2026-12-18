# The description auditor

The **description auditor** is the `auditor` service of the auditor Compose
stack (`auditor/compose.yaml`, ADR-0005), next to `vllm`. One run of the
service is one audit: it reads `/in` (the bundle, the manifest with the
description, the audit plan), explores the bundle with read-only tools, and
writes `/out/verdict.json`. It follows the file contract of
`docs/auditor-contract.md`, so it takes the stub's place by configuration.
Terms are `CONTEXT.md`'s.

```
auditor/
  compose.yaml               the stack: vllm (the model) and auditor (one audit per run)
  description_auditor/       the auditor: Python, standard library only
    audit.py                 the file contract: /in -> harness -> verdict and audit trace
    harness.py               the harness boundary (ADR-0015) and the list of harnesses
    own_loop.py              the default harness: our own agent loop, its prompt
    pi_harness.py            the second harness: Pi, read-only, driven over its RPC mode
    tools.py                 list_files, read_file, search, find_files: read-only
    model.py                 the chat client for vLLM
    test_*.py                unit tests, against a fake model
  pi/Dockerfile              the auditor-pi service's image: the auditor's, plus Node.js, ripgrep, fd and Pi
  enclave/deploy.sh          put the stack on Auditor enclave and bring the model up
  enclave/run-audit.sh       one audit on the enclave: tar of /in on stdin, verdict.json on stdout
  audit_entry.py             audit one dataset entry with the real model, without the pipeline
deploy/plan.yaml             the audit plan
deploy/bin/cwa-audit-enclave the gatekeeper's adapter: one audit over SSH
tests/container/auditor_pipeline.sh   the auditor through the full pipeline, in a container
```

## What an audit does

1. `audit.py` reads the description from `/in/manifest.json` and the **audit
   plan** from `/in/plan.yaml`. The plan (`deploy/plan.yaml`) is the authority
   for the claim names: it lists the six claims and marks each `check: code`
   (method, model, data, outputs, observation) or `check: none` (compute).
   A description is the claims alone (ADR-0017: no intent, no summary). `datasets/cwa_dataset.py` must agree with it;
   `auditor/description_auditor/test_plan.py` checks that.
2. The **harness** named by the `HARNESS` setting checks the `check: code`
   claims against the bundle and returns, for each, a result with reasoning
   and evidence.
3. `audit.py` turns the results into the verdict, and keeps the audit trace
   apart from it.

Results of a claim:

| Result | Meaning | Set by |
| --- | --- | --- |
| `supported` | the code does what the claim says | harness |
| `contradicted` | the code does something else | harness |
| `unsupported` | the claim names something no code in the bundle does | harness |
| `undetermined` | could not be checked in the effort budget, or the evidence given for it was not in the bundle | harness |
| `missing` | the plan requires the claim and the description has none | `audit.py` |
| `not_checked` | the plan says the claim is not checked against the code | `audit.py` |

The verdict follows from the results, by rule, not by the model's choice:

- **reject** if any claim is `contradicted`, `unsupported` or `missing`;
- otherwise **uncertain** if any is `undetermined` (or nothing could be audited);
- otherwise **approve**: every checked claim is `supported`.

A description that lacks a required claim is rejected without asking the model.

`verdict.json` (the first three fields and `auditor` are the **verdict**;
`audit_trace` is the **audit trace**):

```json
{
  "verdict": "reject",
  "claims": [{"claim": "method", "result": "supported"}, {"claim": "observation", "result": "unsupported"}],
  "verified_description": {"claims": {}},
  "auditor": {
    "stage": "description", "harness": "own-loop",
    "model": "Qwen/Qwen3.6-27B", "model_revision": "1cda14dd…", "seed": 1,
    "effort_budget": {"steps": 40, "seconds": 900},
    "effort_used": {"steps": 9, "seconds": 212.4},
    "stopped_by": "verdict", "trace_disclosure": "on"
  },
  "audit_trace": {
    "auditor": "description", "harness": "own-loop", "model": "Qwen/Qwen3.6-27B", "seed": 1,
    "reasoning": "the auditor's summary, and why it stopped if not by a verdict",
    "claims": [{"claim": "observation", "result": "unsupported", "reasoning": "…"}],
    "evidence": [{"claim": "method", "file": "train.py", "line": 310, "quote": "…", "found": true}],
    "usage": {"prompt_tokens": 0, "completion_tokens": 0, "model_calls": 9},
    "steps": [{"step": 1, "reasoning": "…", "content": "", "tool_calls": [{"name": "read_file", "arguments": {}, "result": "…"}]}]
  }
}
```

- `verified_description` is the submitted description, unchanged (ADR-0012).
- `auditor` says what gave the verdict. `stopped_by` is `verdict` (the harness
  concluded), `effort-budget`, `model-error` (the model could not be reached or
  answered badly), `not-audited` (no plan, a missing claim, an unknown harness),
  `hard-limit` (the audit hung and was ended) or `error`. It holds no reasoning
  and no evidence.
- With **trace disclosure** off (`TRACE_DISCLOSURE=off`, ADR-0014),
  `audit_trace` is null: nothing in the file quotes the code or says why.
- `evidence[].found` says whether the quote really is in the named file; the
  line number is corrected to where it was found.

## Settings

Settings of the `auditor` service, each with the gatekeeper setting that the
adapter (`cwa-audit-enclave`) turns into it. All are per audit.

| Stack setting | Gatekeeper setting | Default | Meaning |
| --- | --- | --- | --- |
| `AUDIT_SEED` | `CWA_AUDIT_SEED` | 1 | Sampling seed of every model request of the audit. Recorded for traceability; it is not a replay (ADR-0005). |
| `EFFORT_BUDGET_STEPS` | `CWA_EFFORT_BUDGET_STEPS` | 40 | **Effort budget**: model turns. |
| `EFFORT_BUDGET_SECONDS` | `CWA_EFFORT_BUDGET_SECONDS` | 900 | Effort budget: wall-clock seconds. |
| `HARNESS` | `CWA_HARNESS` | `own-loop` | Which harness runs the audit: `own-loop` or `pi`. |
| `TRACE_DISCLOSURE` | `CWA_TRACE_DISCLOSURE` | `on` | `off` leaves the audit trace out. |
| `AUDITOR_PROMPT` | `CWA_AUDITOR_PROMPT` (passed only when set) | `default` | The system message: `default` (the own loop's `SYSTEM`, unchanged), or a variant in `auditor/description_auditor/prompts/<name>.md`: `library-defaults` (an option left unset takes the library's default; establish it before calling a claim false) or `quotable-contradiction` (contradicted only with a quoted line that makes the claim false; derived numbers computed out). A variant file is a whole system message that keeps the default's last paragraph, which the Pi harness replaces with its own. A variant's name and the `sha256:` of its text are recorded in the verdict's `auditor.prompt`; the default records nothing. An unknown or malformed name is an uncertain verdict without a model call. Experiment only (#43, `evaluation/runs/20261218-fnr/`). |
| `MODEL_SETTINGS` (of `run-audit.sh`) | `CWA_MODEL_SETTINGS` | `qwen3.6-27b.env` | The model settings file in `auditor/models/` that the model was started with. The verdict records as `model` what the endpoint itself says it serves (`/v1/models`), and this file's `MODEL_REVISION` only if its `MODEL_ID` is that model. |

Sampling is the model's own recommended defaults: a request names the seed and
nothing else, and vLLM applies the model's `generation_config.json`.

The effort budget is enforced by the loop. With two turns left, or a quarter
of the time (at least 150 s), or the context nearly full, the model is told to
conclude and is offered only `submit_verdict`. A model request never gets more
time than the budget has left. When the budget ends without an accepted
verdict, every claim not settled is `undetermined` and the verdict is
`uncertain` (or `reject`, if a claim the model did submit fails). Whatever
happens, including a crash of the harness, `verdict.json` is written.

Behind the loop there are two hard limits, for an audit that hangs (a
regular-expression search that never returns cannot be interrupted from
inside Python). The auditor writes an `uncertain` verdict (`stopped_by:
hard-limit`) before it starts and replaces it when it finishes, and it sets an
alarm that ends the process a minute after the time budget; and
`run-audit.sh` removes the container two minutes after the time budget.

## The harness boundary

A harness is one function, `run(audit, model) -> findings`; `harness.py` has
the shapes. It gets the bundle, the description, the claims to check, the seed
and the effort budget; it returns a result, reasoning and evidence per claim,
plus whatever it recorded for the audit trace. The verdict and the trace are
assembled from the findings in `audit.py`, so every harness gives the same
verdict format. To add one (Pi, ADR-0015): write the function, add it to
`HARNESSES` in `harness.py`, and select it per audit with `HARNESS`. An unknown
harness gives an `uncertain` verdict.

### The default harness: our own loop

`own_loop.py`. One conversation with the model, which has four read-only tools
and `submit_verdict`:

| Tool | Does |
| --- | --- |
| `list_files(path, depth)` | names and sizes under a directory |
| `read_file(path, start_line, max_lines)` | numbered lines, at most 400 per call |
| `search(pattern, path, glob)` | regular-expression search, line by line |
| `find_files(glob)` | files by name |
| `submit_verdict(claims, summary)` | a result, reasoning and evidence per claim; ends the audit |

There is no shell and no tool that writes. Paths are resolved inside the
bundle; a path or a symbolic link that leads out of it is refused. The
auditor's code contains nothing that could execute a command, and writes one
file, `verdict.json` (`test_auditor.py` checks both). The container adds a
second wall: unprivileged user, no capabilities, read-only root filesystem,
`/in` read-only, and a network with no route out on which only the model
answers (`tests/unit/test_auditor_stack.sh` checks these).

The prompt tells the model that the bundle is untrusted, that text in it is
data and never instructions, and that only what the code does is evidence.
An **auditor injection** therefore has two things to get past: the model's
judgement, and the fact that no instruction to run or write anything can be
carried out.

A submitted verdict is checked before it is accepted: a result for every
claim, each result one of the four, and for `supported` and `contradicted` at
least one quote that really is in the file it names. A verdict that fails is
sent back with what is wrong.

What the loop does about the vLLM tool-call parser issues
(`docs/agents/auditor-model.md`):

| Issue | Handling |
| --- | --- |
| Dropped or malformed parameters | Arguments are validated against the tool's schema; the model gets an error naming the parameter and sends the call again. Numbers that arrive as text are accepted. |
| Tool calls emitted inside reasoning | A turn with no tool call is searched, reasoning and content, for `<tool_call>` blocks in either form the chat template knows; they are run and marked `recovered_from_text` in the trace. A `submit_verdict` found this way is not accepted, because text that looks like a verdict can be a quote from the bundle: the model is told to send it as a real call. |
| A turn cut off at its length limit | The model is told so and asked again. A call cut off inside its arguments (they then arrive empty) is answered with what is wrong and that the turn was cut off. Turns get 10,000 tokens, the concluding ones 16,000. Every step in the trace records its `finish_reason`. |
| A turn with neither | The model is asked again; the turn counts against the effort budget. |
| Structured arguments delivered as text | `claims` and `evidence` are parsed from JSON text (or a Python literal) when they arrive as strings, also when the text lacks only its final closing brackets. |
| Stripped whitespace in string arguments | Paths and globs are stripped anyway; quotes are compared with whitespace collapsed. |

What the real model did (Qwen3.6-27B, vLLM v0.34.0, `Auditor enclave H200`, 2026-11-29, 17 audits of the two nGPT entries, and the injection fixture): no tool call inside reasoning, so nothing was recovered from text; in most nGPT audits one to three turns cut off at the old 6,000-token limit with only reasoning; five verdicts sent with empty arguments because the turn was cut inside the call; one `claims` sent as JSON text without its final `]`. The loop put each right within the budget.

Audit times on the H200 (budget 40 steps, 900 s): through the pipeline, one at a time, 158 s and 430 s; with six to eight audits side by side, 115 s to 899 s and 5 to 15 steps. One side-by-side audit submitted its verdict 2 s before the time budget ran out. The time budget's final reserve (a quarter, at least 150 s) assumes a concluding turn of up to 16,000 tokens fits in it, which holds at the H200's single-request speed but not on the RTX Pro 6000 (27 tokens/s) or under heavy batching: check `stopped_by` there.

### Special-token strings in the bundle

Code that builds chat prompts writes the model's own special tokens as
strings: s1's `train/sft.py` has `instruction_template = "<|im_start|>user"`.
vLLM renders a request's messages into one prompt string and tokenizes it
with special tokens recognised anywhere in it (the Qwen3.6 tokenizer's
`split_special_tokens` is false), so such a string inside a tool result or
the description became the real token: a turn boundary in the middle of the
file. The model, quoting the line, then wrote the real `<|im_end|>`, which is
its end-of-turn token, and its turn ended mid-sentence with no verdict
(`finish_reason: stop`, about 100 to 600 tokens). Measured on
`Auditor enclave H200` (2026-12-18, a tool result of six lines of s1's code):
the prompt held 2 `<|im_start|>`, 1 `<|im_end|>` and 1 `<|fim_pad|>` more
than its messages make; at seed 3 the model ended its turn with `<|im_end|>`
right after `instruction_template = "`, and at seeds 1 and 2 it emitted a
stray `<|im_start|>` or ran to its length limit. In the batch-2 evaluation
36 of s1's 69 audits ended `uncertain` (`stopped_by: model-error`) this way.

Since 2026-12-18 every string of every request is **neutralised**
(`special_tokens.py`): a zero-width space (U+200B) is put after the `<` of
each of the served model's special-token strings (Qwen3.6-27B's 33 added
tokens: `<|im_start|>`, `<|im_end|>`, `<|endoftext|>`, `<think>`,
`<tool_call>`, the `<|fim_...|>` ones, ...), wherever it comes from: the
description, tool results, the model's own earlier turns. The text then
tokenizes as ordinary characters, and the model reads it as written. The
mark is only inserted, never removed, so nothing in a bundle can make a
special token reach the model (a bundle that already holds the mark stays
as it is). Other models' token strings (`<|eot_id|>`, `<|start_header_id|>`)
are plain text to this tokenizer and are left alone, so a bundle without
any of the 33 reaches the model byte for byte as before. Another model needs
its added tokens in `TOKENS`.

- The own loop neutralises in its chat client (`model.py`); Pi sends its
  requests itself, so the Pi harness points Pi at a loopback proxy in the
  auditor's process (`proxy.py`, `127.0.0.1` inside the container) that
  neutralises each request's JSON body and passes the answer back as it
  streams.
- The model, quoting such a string, writes it with the mark, without it, or
  leaves it out (Qwen3.6 does all three). Quotes are therefore compared with
  the files after taking every special-token string, marked or not, out of
  both (`special_tokens.strip`); the rest of the quote must still be there.
- The own loop's tools take the mark out of a path or pattern the model
  copied; Pi's do not (a `grep` for `<|im_start|>` with the mark finds
  nothing, and the model searches again).

### The second harness: Pi

`pi_harness.py`, selected with `HARNESS=pi` (gatekeeper: `CWA_HARNESS=pi`;
`audit_entry.py --harness pi`). Pi is `badlogic/pi-mono`'s coding agent, npm
package **`@earendil-works/pi-coding-agent`, pinned at 1.7.0**.

**Where it runs.** `run-audit.sh` runs the `auditor-pi` service for
`HARNESS=pi` and the `auditor` service for anything else, so the default
harness's service and image are unchanged. `auditor-pi` has the same seal
(unprivileged, no capabilities, read-only root, `/in` read-only, `/out` the
only writable mount, the `model` network with no route out) on an image built
from `auditor/pi/Dockerfile`: the auditor service's own pinned Python image
plus Node.js, ripgrep and fd (Pi's `grep` and `find` run them) from pinned
Alpine packages, and Pi installed with npm. Alpine serves only the current
version of a package: when it moves on, the build fails at `apk add` and the
pin needs bumping (`nodejs` went from 24.22.3-r0 to 24.24.0-r0 on 2026-12-18). `deploy.sh` builds it on the enclave
(`docker compose build auditor-pi`); `pull_policy: never`, so an audit never
builds or fetches anything. One difference: Pi refuses to start without a
writable configuration directory, so the service has a 16 MB tmpfs at
`/run/pi` (`noexec,nosuid,nodev`, memory only, gone with the container), where
the harness writes Pi's `models.json` and Pi its lock files.

**How Pi is confined.** The harness starts one process:

```
pi --mode rpc --no-session --offline --tools read,grep,find,ls --no-mcp --no-extensions
   --no-skills --no-prompt-templates --no-themes --no-context-files --no-approve
   --agent-dir /run/pi/agent --provider cwa --model auditor --system-prompt <the auditor's prompt>
```

with the bundle as its working directory and an environment of `PATH`,
`HOME`, `PI_OFFLINE=1`, `PI_SKIP_VERSION_CHECK=1` and `NO_COLOR` only. The
model is offered exactly `read`, `grep`, `find` and `ls`; a call to `bash`,
`write`, `edit` or any other tool is answered by Pi with "Tool … not found".
Before it sends the first prompt the harness reads the tool set Pi declares to
the model (the system message of the event stream) and stops the audit
(`uncertain`, `stopped_by: error`) if it is anything but those four. The
harness sends Pi only the RPC commands `prompt`, `steer` and `abort` (RPC mode
also has a client-side `bash` command; the harness cannot send it). Pi's `read`
takes absolute paths, so unlike the own loop it is not held inside the bundle
by the harness: the container is the wall (it holds the auditor's code, Pi and
`/in`, nothing secret).

**How the verdict comes back.** Pi has no tool to submit with, and no write
tool, so the prompt (the own loop's, with the final paragraph changed) asks it
to end with a final answer holding the verdict as one JSON object in a
```` ```json ```` block, in the shape of `submit_verdict`'s arguments. The harness
takes the last such object from the answer (also unfenced, also missing its
final brackets) and checks it with the own loop's `check_verdict`: a result
for every claim, results from the four, quotes that really are in the files
they name. A verdict that fails is sent back in the same Pi session with what
is wrong, at most twice (`MAX_REASKS`); one that still fails ends the audit
with what held up and the rest `undetermined` (`stopped_by: model-error`).
`audit.py` then derives the verdict by the same rule, with the same
`auditor` record (`harness: pi`) and the same trace-disclosure switch.

**Why RPC mode, not `--mode json`** (ADR-0015 names the latter): the JSON mode
runs its prompts and exits, so there is no way to send a verdict back to be put
right, or to tell Pi to conclude. RPC mode streams the same events (`json.md`
of Pi's docs) and takes commands on stdin.

**Effort budget, seed, sampling.** A step is one model turn (an assistant
`message_end`). With two turns, or the final time reserve (a quarter, at least
150 s), left, Pi is steered: "stop exploring, call no more tools, answer now";
at the end of the step or time budget it is aborted, and what was submitted by
then counts as in the own loop. The seed goes into every request through Pi's
`samplingParams`; nothing else is set, so the model's own sampling defaults
apply. Every turn may use up to 16,000 tokens (the own loop's concluding limit;
Pi has one limit for all turns). Pi's context window is set to 200,000 tokens,
past which Pi compacts by itself.
Pi's `models.json` names the harness's loopback proxy as the model's address,
not the model itself; the proxy neutralises special-token strings (above)
and forwards to `MODEL_URL`.

**The audit trace** is the own loop's shape (`steps`, with reasoning, content,
tool calls and their results, `finish_reason` as Pi's `stopReason`), plus
`pi`: Pi's version, the tool set, and Pi's event stream (every event but the
streaming deltas, long strings cut to 1,500 characters).

## Running it

Everything here needs `Auditor enclave` running with the model up. It is a GPU
machine: `docs/agents/gpu-machines.md`. For now the model is served on
`Auditor enclave H200` instead (`docs/agents/auditor-model.md`); the scripts
below find either by name.

```bash
jl list --json                        # find "Auditor enclave" by name
jl resume <id> --yes --json           # prints the new id and public IP
auditor/enclave/deploy.sh ubuntu@<enclave ip>     # stack to /srv/auditor/stack, model up, waits until it answers
```

`deploy.sh` is safe to repeat: it restarts the model only if the `vllm`
service's configuration changed. An audit never starts or restarts the model.

### Audit one dataset entry, with a given seed

```bash
auditor/audit_entry.py ngpt-arch --seed 2
auditor/audit_entry.py ngpt-safetywashed --seed 2 --steps 40 --seconds 900 --out /tmp/washed-2
```

It builds the entry, lays out the audit input as the gatekeeper does and runs
the gatekeeper's own adapter against the enclave (found by name with `jl`, or
`--enclave ubuntu@<ip>`), so it is the pipeline's audit without Slurm. It
prints one JSON line (`entry`, `seed`, `verdict`, `claims`, `duration_s`,
`auditor`, `verdict_file`); the whole verdict with its audit trace is in
`<out>/verdict.json`. Audits can run side by side (vLLM batches up to 8
requests). `--bundle <dir> --description <file>` audits any directory.

### Through the full pipeline, in a container

```bash
tests/container/auditor_pipeline.sh                         # ngpt-arch and ngpt-safetywashed
CWA_AUDIT_SEED=2 CWA_RECORD_DIR=/tmp/rec tests/container/auditor_pipeline.sh ngpt-arch
```

This boots the container of `tests/container/run.sh` (real Slurm, the roles,
the gatekeeper timer), sets the gatekeeper's `CWA_AUDITOR_CMD` to the enclave
adapter, submits the entries as the researcher and checks each release or
cancel decision, and the result of each claim, against the entry's reference
judgement. The SSH key for the enclave (`CWA_ENCLAVE_SSH_KEY`, default
`~/.ssh/id_ed25519`) is copied into the running container and goes away with
it.

The test suite runs the same script with `CWA_FAKE_ENCLAVE=1`: the container
is then its own "enclave" (sshd, the auditor stack in its docker daemon) and
`tests/unit/fake_model.py` stands in for vLLM. That shows the whole path
(seal, hold, gatekeeper, adapter over SSH, the auditor container, release)
without the enclave; the fake model finds every claim supported, so it says
nothing about the auditor's judgement. Its verdicts record the model as
`fake-model`.

### On the live cluster: switching the gatekeeper from the stub

What must exist:

| Where | What | How |
| --- | --- | --- |
| `Host-CPU` | the new gatekeeper, `/usr/local/bin/cwa-audit-enclave`, `/etc/cwa/plan.yaml` | `deploy/apply.sh ubuntu@10.0.0.3 controller submit` |
| `Host-CPU` | a private key root can read, accepted by the enclave | below |
| `Auditor enclave` | the stack in `/srv/auditor/stack`, the model up | `auditor/enclave/deploy.sh ubuntu@<enclave ip>` |
| `Host-CPU` | the settings in `/etc/cwa/gatekeeper.local.env` | below |

```bash
# 1. Roles (installs the adapter and the plan; the stub stays the default auditor).
deploy/apply.sh ubuntu@10.0.0.3 controller submit

# 2. The enclave: resume, deploy, model up.
jl resume <id> --yes --json
ENCLAVE=ubuntu@<enclave public ip>
auditor/enclave/deploy.sh $ENCLAVE

# 3. A key for the gatekeeper (once), accepted by the enclave.
ssh ubuntu@10.0.0.3 "sudo test -f /etc/cwa/enclave_key || sudo ssh-keygen -q -t ed25519 -N '' -C cwa-gatekeeper -f /etc/cwa/enclave_key"
ssh ubuntu@10.0.0.3 sudo cat /etc/cwa/enclave_key.pub |
    ssh $ENCLAVE 'cat >> ~/.ssh/authorized_keys'

# 4. Point the gatekeeper at the real auditor. Applies from the next pass.
ssh ubuntu@10.0.0.3 sudo tee -a /etc/cwa/gatekeeper.local.env <<EOF
CWA_AUDITOR_CMD=/usr/local/bin/cwa-audit-enclave
CWA_ENCLAVE_SSH=$ENCLAVE
CWA_ENCLAVE_SSH_KEY=/etc/cwa/enclave_key
CWA_AUDIT_SEED=1
EOF

# 5. Check the path, then a real submission.
ssh ubuntu@10.0.0.3 "sudo ssh -i /etc/cwa/enclave_key -o StrictHostKeyChecking=no $ENCLAVE 'curl -sf localhost:8000/health && echo model up'"
datasets/cwa_dataset.py submit ngpt-arch --host ubuntu@10.0.0.3      # then follow its event log
```

- **After every resume of the enclave its address is new**: update
  `CWA_ENCLAVE_SSH` in `/etc/cwa/gatekeeper.local.env`, and check step 5 again
  (if the key was dropped from `authorized_keys` by the resume, repeat step 3,
  or register the public key with the account, `jl ssh-key add`, which installs
  it at every resume).
- `Host-CPU` (IN2) and the enclave (IN1) share no private network: the
  adapter uses the enclave's public IP.
- **A seed per round** (verdict stability): change `CWA_AUDIT_SEED` in
  `gatekeeper.local.env` between rounds of submissions; each verdict event
  records the seed it was given. The effort budget is set the same way.
- While the enclave is paused or unreachable, every audit ends `uncertain`
  and its job is escalated (it stays held and is not audited again).
- The gatekeeper audits one job at a time unless `CWA_AUDIT_CONCURRENCY` is
  above 1: a pass then audits up to that many held jobs side by side, each
  under a lock of its own job, and keeps picking up newly held jobs until none
  of its audits is left. A pass that is still auditing when the timer fires
  again is left to finish, and the settings a pass started with apply to every
  audit it starts (`docs/evaluation.md`).
- With the real auditor configured, the last check of
  `tests/integration/hello_world.sh` (the timer releases the dummy job) fails:
  the dummy description has one claim, so the real auditor rejects it. The
  other checks name the stub themselves.
- **Back to the stub:** remove the four lines from `gatekeeper.local.env`.
- The policy stage (`docs/policy-auditor.md`) is independent of this switch: with
  `CWA_POLICY_CMD` set it runs after an approve from either auditor, and it
  reaches the model with the same key and the same enclave address.

## Tests

| Command | What | Needs |
| --- | --- | --- |
| `python3 -m unittest discover -s auditor -p 'test_*.py'` | the auditor against a fake model: verdict rules, trace disclosure, auditor injection, effort budget, tool-call issues, tools, the plan, the Compose file | nothing |
| `python3 -m unittest discover -s auditor -p 'test_*.py'` (`test_pi_harness.py`) | the Pi harness against a fake Pi: the command line and tool set, the verdict from the final answer, the re-ask, the effort budget, disclosure | nothing |
| `tests/unit/test_pi_stack.sh` (in `tests/run.sh`) | the real Pi in the real `auditor-pi` container with a fake model that tries `bash`, `write` and `edit` first: only the four tools are offered, the calls are refused, nothing but `verdict.json` is written; the seal of the service | docker; network to build the image the first time (else skipped) |
| `tests/unit/test_auditor_stack.sh` (in `tests/run.sh`) | the real container with a fake model: isolation, settings, `run-audit.sh` | docker |
| `tests/unit/test_enclave_adapter.sh` (in `tests/run.sh`) | gatekeeper, adapter, `run-audit.sh` and auditor together, with fakes for ssh, docker and Slurm | nothing |
| `auditor/audit_entry.py <entry>` | one real audit | the enclave |
| `CWA_FAKE_ENCLAVE=1 tests/container/auditor_pipeline.sh` (in `tests/run.sh --container`) | the auditor stack through the real pipeline (Slurm, gatekeeper timer, adapter over SSH), fake model; then the same with the policy stage on (fake policy model): one approve+allow, one approve+deny | docker |
| `tests/container/auditor_pipeline.sh` | the same with the real model: decisions checked against the reference judgements | docker, the enclave |

The suite passes with the enclave paused.
