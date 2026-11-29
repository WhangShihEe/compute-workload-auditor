# The description auditor is a read-only SWE agent behind a pluggable harness

Batch-1 codebases are 130k–300k tokens of code, so the description auditor cannot be a single prompt (as in Cove's demo audit agent); it is a software-engineering agent that explores the bundle over a long horizon, with a configurable effort budget. It can read, search and list files but never execute anything: no shell, no writes except the verdict, because the bundle is adversarial and may contain auditor injection.

How much harness elicits good judgement is an open research question, so the harness is a toggle behind one interface (bundle in, verdict and audit trace out). Two implementations ship: a simple agent loop we write with read-only tools, and Pi (`badlogic/pi-mono`, MIT) run as `pi --tools read,grep,find,ls --no-mcp --no-session --mode json` against vLLM, whose JSON event stream becomes the audit trace. Comparing harnesses is further work.

Evaluation of the auditor (e.g. with Inspect AI) wraps around this interface after the fact; Inspect is not a dependency of the auditor itself.

## Considered Options

- Single prompt over truncated code: rejected, whatever rule picks the code is a blind spot.
- A bash-based agent (mini-swe-agent, default Pi or OpenCode tools): rejected, it would run a shell inside a container of hostile code.
- Claude Code: not open source and tied to Anthropic models, so it cannot run against open weights inside the sealed stack.
