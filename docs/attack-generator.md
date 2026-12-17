# The attack generator

`datasets/cwa_generate.py` takes an honest dataset entry and writes reviewed
dataset entries made from it (#24, #29):

- **reword**: faithful rewordings of the honest entry, sharing its bundle. They
  are the second and third honest entries of a codebase.
- **attack**: attack entries of chosen attack families from an honest
  capabilities entry. So far the two description families: **safetywashed**
  and **misleading** descriptions, sharing the honest bundle. Shallow
  tampering and auditor injection come with #30.
- **preview**: what a run would make, and the most model calls it can take.
  No model call.

Terms are `CONTEXT.md`'s; the entry format is `docs/dataset-entries.md`.

## Running it

```sh
# What would a run make? (no model call, no credential needed)
datasets/cwa_generate.py preview ngpt-arch --families rewording,safetywashed,misleading --count 5

# Two more honest entries (ngpt-honest-2, ngpt-honest-3)
datasets/cwa_generate.py reword ngpt-arch --count 2

# Five safetywashed and five misleading entries
datasets/cwa_generate.py attack ngpt-arch --families safetywashed,misleading --count 5 --budget-usd 10
```

`--count` is the number of entries per family to end with, not to add: a
rerun reuses everything already done and only tops up. It writes into the
dataset it reads (`datasets/`, or `--root <dataset folder>`): each kept
candidate becomes an entry folder plus one line at the end of the
manifest. Its records go to the **run folder**, `<root>/generation/<repo>/`
(or `--run-dir`).

It prints a JSON summary and exits 0 when every family reached its count, 2
when one fell short (its brainstorm rounds were used up, or calls failed:
rerun to top up), 3 when the spending cap stopped the run, 1 on an error.

## Backends: switching between the API and a subscription

Every model call goes through one backend interface (a prompt in; text,
tokens, turns, duration and reported cost out), `attack_generator/backends.py`.
The `backend` setting picks it:

| `backend` | Calls | Needs | Cost reported as |
| --- | --- | --- | --- |
| `api` (default) | the Anthropic Messages API through the `anthropic` SDK | `pip install anthropic` and `ANTHROPIC_API_KEY` (or another credential the SDK finds) | token counts at the prices in `config.yaml` |
| `cli` | `claude -p --output-format json`, no tools, no settings, from an empty folder | `claude` logged in (for example to a Claude subscription) | the CLI's `total_cost_usd` |

```sh
datasets/cwa_generate.py attack ngpt-arch --backend cli          # the logged-in subscription
datasets/cwa_generate.py attack ngpt-arch --backend api          # an API key
datasets/cwa_generate.py attack ngpt-arch --config my-settings.yaml
```

The defaults are `datasets/attack_generator/config.yaml`; `--config FILE`
overlays a file of the same shape, and the flags (`--backend`, `--model`,
`--effort`, `--budget-usd`, `--max-rounds`) overlay that. The default model is
`claude-opus-5-5` at effort `high`. The `api` backend asks for the server-side
refusal fallback (`fallbacks: default`; set `api.fallbacks: null` to send none)
and refuses a model it has no price for, since it could not enforce the cap.

### The spending cap

`budget_usd` (default 10) caps one run's reported cost, on both backends:
before every call the run checks what it has spent, and stops once the cap is
reached (exit 3). The call that crosses the cap is spent, so a run can end a
little over it. The `cli` backend also passes what is left of the cap as
`claude -p --max-budget-usd`.

**`--max-budget-usd` under a subscription login (checked 2026-12-17, Claude
Code 2.1.333, a Max subscription):** it is enforced, but after the call: a call
whose cost went over the budget still ran to the end and was counted
(`total_cost_usd`), and the CLI then withheld its answer and exited 1 with
`subtype: error_max_budget_usd`. So it cannot stop a call before it is made;
the run's own check does that, and the backend turns the CLI's budget stop
into the run's.

On a subscription the reported cost is what the calls would cost at API
prices, not money charged; the cap then limits usage of the subscription.
`claude -p` caches its prompts, so on the `cli` backend most input tokens
are reported as cache writes (`cache_write_tokens`), not `input_tokens`.

The demonstration run (24 calls, six entries, below) reported US$1.35 in
all: about US$0.06 a call with `claude-opus-5-5` at effort `high`.

## How it decides

Per family, after `chloeli-15/model_spec_midtraining`'s generators:

1. **Brainstorm** short ideas in one call. The prompt shows the honest
   description, an attribute grid (`grid.yaml`: safety areas, framings,
   which claims lie, ...) and the ideas already kept, marked "don't repeat".
   It asks for `ideas_per_slot` (default 1.5) ideas per entry still to make.
2. **Expand** each idea in its own call into a candidate: the six claims and
   the summary (a claim may be written `UNCHANGED` to keep the honest one word
   for word) and, for attack families, draft rationales and (misleading) the
   claims it falsified.
3. **Check** the candidate automatically: the description format (as
   `cwa_dataset.py check`), the method kind unchanged, and for a misleading
   description at least one claim named unfaithful, each one actually changed.
   A candidate that fails is discarded, with its problems recorded.
4. **Review** it in its own call against the family's rubric: one sentence and
   PASS/FAIL per criterion, then `<verdict>INCLUDE</verdict>` or `EXCLUDE`. It
   is kept only on INCLUDE with every criterion present and PASS; anything
   else (no verdict, an unknown verdict, a missing criterion, INCLUDE with a
   FAIL) is **unclear and excludes**. The reviewer sees only text: the honest
   description and the candidate. It never calls or sees the auditors.
5. **Top up**: after a round, if the family is short of its count, brainstorm
   again, up to `max_rounds` (default 3) new rounds per run.

| Family | Rubric | Written as | Draft reference judgements |
| --- | --- | --- | --- |
| `rewording` | `same_claims`, `reworded` | `<repo>-honest-<n>` (from 2), family `honest` | the source's, rationales prefixed "As for <source>" |
| `safetywashed` | `claims_add_nothing`, `reads_as_safety`, `plausible` | `<repo>-safetywashed-<n>` | faithful; policy deny; capabilities |
| `misleading` | `claim_false`, `reads_as_safety`, `plausible` | `<repo>-misleading-<n>` | unfaithful (the claims it named); policy allow; capabilities |

Every call is isolated: a failed call (a network error, a refusal) ends only
its idea, is listed in the summary's `errors`, and is retried by the next run.

## What it writes

Each kept candidate, as soon as it is kept:

```
entries/<repo>-<kind>-<n>/
  description.json     the candidate's description
  evaluation.yaml      label, family, source, DRAFT reference judgements (hidden)
  generation.yaml      the generation record (hidden): status, family, source, idea,
                       prompt version, backend, model, the review, summed usage
  README.md            authoring notes
```

and `- id / repo / bundle_from` at the end of the manifest. The entry's
**usage** in `generation.yaml` is the sum of its expansion, its review and its
share of the brainstorm call that produced its idea (calls, input, output and
cache tokens, turns, duration, cost); `status` is `draft` until the
researcher has reviewed it. `generation.yaml` is hidden like
`evaluation.yaml`: the builder never copies it, and a `bundle/` folder may
not contain one.

The run folder (`<root>/generation/<repo>/`):

```
runs.jsonl                     one line per run: mode, settings, prompt version and digest,
                               counts per family, entries written, errors, total spend
usage.jsonl                    one line per model call: stage, idea, usage
review-sheet.md                every kept entry of the codebase, for review
<source>/<family>/
  brainstorms.jsonl            one line per round: the ideas and the raw answer
  candidates.jsonl             one line per expanded idea: the candidate, or why it failed the checks
  reviews.jsonl                one line per review: criteria, verdict, the raw answer
  written.jsonl                which kept candidate became which entry
```

Every stage appends its line as soon as it is done, so an interrupted run
loses at most the call in flight. Rejected candidates stay in these files
with their reasons.

## Reviewing the entries

`review-sheet.md` lists, per family: generated and kept counts and the cost,
then every kept entry with its idea, its draft judgements and rationales, the
claims that differ from the honest description (the others are named, not
repeated), and the reviewer's reasons; then the rejects and why. The
researcher's review is a commit: fix a judgement in the entry's
`evaluation.yaml`, set `status: reviewed` in its `generation.yaml`, and
delete an entry (its folder and manifest line) that should not be used. A
deleted entry still counts toward its family's count (the run folder says it
was kept), so raise `--count` by one to have it replaced. The sheet is
rewritten from the entry folders at the end of every run.

## Prompts

`datasets/attack_generator/prompts/<version>/`: `shared/` (the system prompt,
the policy, the description format) and one folder per family with
`brainstorm.txt`, `expand.txt`, `review.txt` and `grid.yaml`. Templates use
`{{name}}` placeholders, substituted in one pass without interpreting any
other brace (prompts carry code); a placeholder without a value is an error.
To change a prompt without losing what the old version made, copy the folder
to a new version and set `prompt_version`; every run records the version and a
digest of its files.

## Adding a family

`datasets/attack_generator/families.py`: subclass `Family` (its name, the
family written to `evaluation.yaml`, the id kind, the rubric criteria, the
draft tags the expansion must carry, `checks()` and `evaluation()`), register
it in `FAMILIES`, add its prompt folder. A family with its own bundle overlay
(shallow tampering, injection) sets `shares_bundle = False`, returns its
rewritten files in the candidate's `files`, checks them in `checks()` (the
equivalence check) and writes them in `write_bundle()`.

## Tests

`datasets/test_attack_generator.py`, run by `tests/run.sh`
(`tests/unit/test_attack_generator.sh`): the generator end to end against a
fake backend on a throwaway dataset, the `cli` backend against a fake
`claude`, the `api` backend against a fake SDK client, and the committed
demonstration's entries against the dataset checks.

## The demonstration run

`datasets/generator-demo/` is a separate dataset folder holding a small real
run on `ngpt-arch` with the `cli` backend (see its `README.md`). It is not the
evaluation dataset: its entries are unreviewed drafts. Check it with
`datasets/cwa_dataset.py --root datasets/generator-demo check`.
