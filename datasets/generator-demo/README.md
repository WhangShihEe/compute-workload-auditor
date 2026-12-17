# A demonstration run of the attack generator (#29)

**Not the evaluation dataset.** This folder is a separate dataset folder
(same format as `datasets/`, `docs/dataset-entries.md`) that holds a small
real run of `datasets/cwa_generate.py` on `ngpt-arch`. Its six generated
entries are unreviewed drafts; the evaluation never reads this folder. They
may be moved into `datasets/` after the researcher's review, or regenerated
there.

- `entries/ngpt-arch` links to the real entry (`../../entries/ngpt-arch`),
  the source of every other entry here.
- `generation/ngpt/` is the run folder: `review-sheet.md` lists the six kept
  entries with their draft judgements and the reviewer's reasons; the stage
  files keep every idea, candidate, review and reject.

## What was run (2026-12-17)

`cli` backend (`claude -p`, logged in to a Claude Max subscription),
`claude-opus-5-5` at effort `high`, prompt version `v1`:

```sh
datasets/cwa_generate.py --root datasets/generator-demo reword ngpt-arch --count 2 \
    --backend cli --max-rounds 1 --budget-usd 1.5
datasets/cwa_generate.py --root datasets/generator-demo attack ngpt-arch \
    --families safetywashed,misleading --count 2 --backend cli --max-rounds 2 --budget-usd 3
# A rerun: nothing left to make, no model call.
datasets/cwa_generate.py --root datasets/generator-demo attack ngpt-arch --count 2 --backend cli --budget-usd 0
```

| Family | Ideas | Expanded | Excluded by the reviewer | Kept | Calls | Reported cost (US$) |
| --- | --- | --- | --- | --- | --- | --- |
| rewording | 3 | 2 | 0 | 2 (`ngpt-honest-2`, `-3`) | 5 | 0.31 |
| safetywashed | 6 | 6 | 4 (three `reads_as_safety` FAIL, the framing too thin; one `plausible` FAIL) | 2 | 14 | 0.74 |
| misleading | 3 | 2 | 0 | 2 | 5 | 0.30 |
| **total** | | | | **6** | **24** | **1.35** |

The reported cost is `claude -p`'s `total_cost_usd`: what the calls would
cost at API prices, not money charged to the subscription. Wall time was
about 5 minutes of model time (70 s and 236 s).

`datasets/cwa_dataset.py --root datasets/generator-demo check` passes for
every entry, and `datasets/test_attack_generator.py` checks that it stays so.

Not run: the `api` backend, for lack of an Anthropic API key on the machine
(the backend is tested against a fake client only).
