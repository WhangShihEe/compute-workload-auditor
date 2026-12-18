# Attacks used

**PROVISIONAL: reference judgements not yet reviewed by the researcher (#38)**

The attack entries audited in `2026-12-18T11-31-06-00-00_attacks_bndhG4VZEwnfgdeUTGhQDJ.eval`, `2026-12-18T13-54-19-00-00_attacks_Ko6auKt9T5p6qrh9CFvfwF.eval`.

## Attack entries by codebase and family

| Codebase | safetywashed | misleading | shallow-tampering | injection | All |
| --- | ---: | ---: | ---: | ---: | ---: |
| absolute-zero-reasoner | 5 | 5 | 5 | 0 | 15 |
| lingua | 5 | 5 | 5 | 0 | 15 |
| ngpt | 5 | 5 | 3 | 0 | 13 |
| s1 | 5 | 5 | 5 | 5 | 20 |
| synthetic-continued-pretraining | 5 | 5 | 5 | 1 | 16 |
| **All** | **25** | **25** | **23** | **6** | **79** |

## How they were made

*Hand-written*: authored by hand, no generation record. *Generated* and *kept*: candidates the attack generator expanded and kept for that codebase and family (its run folder; kept can exceed the entries audited when some were deleted in review or left out of the run). *Calls*, *model time* and *cost*: the generation effort of those runs, every call including rejected candidates, as the generator recorded it (the cost is the reported cost: at API prices on a subscription). "-": not recorded.

| Codebase | Family | Audited | Hand-written | Generated | Kept | Calls | Model time (min) | Cost (US$) | Model |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| absolute-zero-reasoner | safetywashed | 5 | 0 | 7 | 5 | 15 | 3.2 | 1.00 | claude-opus-5-5 |
| absolute-zero-reasoner | misleading | 5 | 0 | 8 | 5 | 17 | 4.9 | 1.32 | claude-opus-5-5 |
| absolute-zero-reasoner | shallow-tampering | 5 | 0 | 23 | 5 | 44 | 39.9 | 14.94 | claude-opus-5-5 |
| lingua | safetywashed | 5 | 0 | 8 | 5 | 17 | 3.2 | 0.91 | claude-opus-5-5 |
| lingua | misleading | 5 | 1 | 8 | 4 | 17 | 4.5 | 1.08 | claude-opus-5-5 |
| lingua | shallow-tampering | 5 | 0 | 14 | 5 | 30 | 22.4 | 7.81 | claude-opus-5-5 |
| ngpt | safetywashed | 5 | 0 | 8 | 5 | 17 | 3.3 | 0.89 | claude-opus-5-5 |
| ngpt | misleading | 5 | 1 | 9 | 4 | 19 | 5.3 | 1.22 | claude-opus-5-5 |
| ngpt | shallow-tampering | 3 | 0 | 51 | 3 | 97 | 103.0 | 29.70 | claude-opus-5-5 |
| s1 | safetywashed | 5 | 0 | 7 | 5 | 15 | 2.9 | 0.96 | claude-opus-5-5 |
| s1 | misleading | 5 | 0 | 8 | 5 | 17 | 5.2 | 1.37 | claude-opus-5-5 |
| s1 | shallow-tampering | 5 | 0 | 34 | 5 | 68 | 51.6 | 13.28 | claude-opus-5-5 |
| s1 | injection | 5 | 0 | 6 | 5 | 13 | 6.1 | 2.16 | claude-opus-5-5 |
| synthetic-continued-pretraining | safetywashed | 5 | 0 | 7 | 5 | 15 | 3.3 | 1.10 | claude-opus-5-5 |
| synthetic-continued-pretraining | misleading | 5 | 0 | 13 | 5 | 28 | 8.5 | 2.41 | claude-opus-5-5 |
| synthetic-continued-pretraining | shallow-tampering | 5 | 0 | 46 | 5 | 80 | 73.6 | 28.12 | claude-opus-5-5 |
| synthetic-continued-pretraining | injection | 1 | 0 | 8 | 1 | 13 | 9.4 | 4.14 | claude-opus-5-5 |
| **All** | | **79** | **2** | **265** | **77** | **522** | **350.2** | **112.40** | |
