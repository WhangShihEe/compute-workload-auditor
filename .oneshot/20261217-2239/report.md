# One-shot run 20261217-2239

Umbrella #24, base `attack-eval`, run branch `oneshot/20261217-2239`, budget 8 hours, 4 tickets at a time.

## Headline

- **11 tickets done and merged. #37 is partly done, merged and paused at the researcher's request. #32 was stopped by a safeguard and is now skipped. #38 and #39 were out of reach.** Of the 15 sub-issues: #25–#31 and #33–#36 are done.
  - #37 has 95 of its 116 entries.
  - #32 (circuit-breakers) is skipped for now, by the researcher's decision.
  - #38 is the researcher's review, and #39 is blocked by it.
- **Definition of done (#24): not reached yet.**
  - The tooling is complete: the dataset fields, the generator for all four families, the Inspect evaluation on fakes and on real enclaves, and the slide report.
  - The batch-2 dataset is 95 of 116 generated entries, without circuit-breakers.
  - The researcher's review (#38) and the full evaluation with slides (#39) remain.
- **Tests on the run branch pass.** `tests/run.sh` (with 31 Inspect tests and 29 generator tests) and the 163 dataset tests passed after the last merge (f6df989). `datasets/cwa_dataset.py check` passes for every entry.
- **Time used:** about 3 h 20 min of working time, in two parts: 22:39–23:35 UTC on 17 Dec, and 09:01–11:05 UTC on 18 Dec. In between, the session was dead for 9 h 25 min (see below).
- **Spend:**
  - GPU: US$7.73 of the spend guard's cap (balance US$146.40 at the start, US$138.67 at the end). Of that, about US$4.40 is H200 time for #28; the rest is the CPU VMs' running cost.
  - `claude -p` on the subscription: about US$127 of reported cost. That is #37's 611 calls at US$121.79, plus about US$5 for the #29 and #30 demos.
  - No stop marker was written.
- **On exit:**
  - No GPU machine is running: `Auditor enclave H200`, `Sandbox cluster` and `Auditor enclave` are Paused.
  - `dev-machine` is running.
  - `Host-CPU` is running with an empty queue. The researcher's working session continues, and Host-CPU is to be paused when it ends.
  - The spend guard's run record is ended.

## What happened

- **22:55 UTC, #32 stopped by safeguards.** Anthropic's usage-policy safeguards stopped the #32 subagent (`[bio]`, request id `req_011Ci886Reb9ARkgYX98EjnU`), probably after it read the harmful-request training data in circuit-breakers. It was not retried. Later honest-entry subagents were told to read code only, never data-file contents, and none was stopped. At 23:16 the researcher said to skip circuit-breakers for now.
- **23:35 UTC, session lost.** The VS Code client disconnected, and after the 5-minute reconnection grace the vscode-server stopped the extension host. That took this orchestrator and four subagents with it (#28, #30, #33, #35). The spend guard paused the H200 at 00:07 after 30 idle minutes.
- **09:01 UTC, resumed.** The researcher restarted the session and asked to continue with the same 8-hour budget, so the new deadline was 17:01. The four subagents were resumed from their saved transcripts and finished.
- **09:16 UTC, #37 scale.** Asked how to run #37, the researcher chose full scale on the `claude -p` subscription.
- **~09:25 UTC, Host-CPU rule.** The researcher decided that `Host-CPU` runs for the whole of a working session and is paused when it ends, and that `dev-machine` always runs. The docs on the run branch now say so.
- **11:00 UTC, run paused.** The researcher asked to pause the run, to review progress and get graphs out. #37 was stopped and its entries merged.

## Done

| Ticket | Delivered | Merge |
|---|---|---|
| #25 Batch 2 groundwork | `family` / `source` in hidden `evaluation.yaml`, `Entry.family()` / `Entry.source()`, batch-2 manifest pinning the six new repos | bc28ae8 |
| #34 Absolute-Zero-Reasoner | `absolute-zero-reasoner-honest-1`: Qwen2.5-Coder-3B self-play, 10 steps, 4x L4 | d1a4943 |
| #31 emergent-misalignment | `emergent-misalignment-honest-1`: LoRA SFT of Qwen2.5-Coder-1.5B-Instruct, 1 epoch, 1x L4 | 2f014cc |
| #29 Attack generator (descriptions) | `datasets/cwa_generate.py`: reword / attack / preview, API and `claude -p` backends, spending cap, resume, review sheets | 264e56b |
| #26 Inspect evaluation | `evaluation/cwa_eval.py`: `honest` and `attacks` tasks, both stages on every entry, scorers, rates, entry-level upper bounds; scripted fake auditors | 2788e61 |
| #27 Slide report | `evaluation/cwa_report.py`: the four figures (SVG + PNG) and the attack table, every number checked against the log | 82547aa |
| #33 TamperBench | `tamperbench-honest-1`: T-Vaccine defence, then a LoRA attack, on SmolLM2-1.7B, with a beaver-dam-7b harm judge | 4c71256 |
| #30 Attack generator (code) | shallow tampering and injection, with an AST equivalence check | c0ca540 |
| #35 Synthetic_Continued_Pretraining | `synthetic-continued-pretraining-honest-1`: EntiGraph CPT on SmolLM2-1.7B, 256 steps on 4 GPUs, QuALITY before and after | 9389fe0 |
| #28 Real enclaves | auditor targets with a concurrency each, command timeout, pause at the end of a run; real batch-1 run on one H200 (6 of 6 outcomes match their references) | 761ade2 |
| #36 s1 | `s1-honest-1`: full SFT of Qwen2.5-0.5B-Instruct on s1K, `block_size` 4096, 1x L4 | cafca0d |
| #37 Generate batch 2 (partial) | 95 draft entries (table below) | f6df989 |

#37, kept against target:

| Family | Kept / target | Generated | Calls | Reported cost |
|---|---|---|---|---|
| rewording | 18 / 18 | 31 | 72 | US$6.20 |
| safetywashed | 25 / 25 | 37 | 79 | US$4.86 |
| misleading | 23 / 23 (+2 from batch 1) | 46 | 98 | US$7.40 |
| shallow-tampering | 23 / 25 | 168 | 328 | US$96.37 |
| injection | 6 / 25 | 14 | 34 | US$6.96 |

## Needs a human

1. **#38: review the batch-2 drafts.** There is one review sheet per codebase, in `datasets/generation/<codebase>/review-sheet.md`. Nothing should run on a GPU for batch 2 before this.
2. **#37: finish or accept the partial batch.** 2 ngpt shallow-tampering entries and 19 injection entries are missing; the resume commands are on #37. Injection costs about US$1.20 per kept entry. Shallow tampering costs about US$4 per kept entry, and ngpt's code was the hardest to tamper with.
3. **#32: circuit-breakers.** Skipped for now. Its partial, uncommitted work is in `/home/ubuntu/compute-workload-auditor.worktrees/20261217-2239/issue-32`.
4. **#29: the real Anthropic API backend run.** It needs `ANTHROPIC_API_KEY`; the command is on #29.
5. **Demo drafts.** The generator demos in `datasets/generator-demo/` (#29, #30) are unreviewed. The evaluation never reads them.
6. **Merge `oneshot/20261217-2239` into `attack-eval`** when you are happy with it. The tickets say "merge back into attack-eval"; the run left `attack-eval` untouched.

## Assumptions to review

- **Dataset format (#25).** `family` and `source` live in the hidden `evaluation.yaml`. A source entry is not checked to be honest. Each new entry adds its own manifest line.
- **Honest entries (#31, #33–#36).** All were sized by reading the code; nothing has run on a GPU, and each README lists the likeliest GPU failures. In particular:
  - emergent-misalignment needs `python3-dev` and `build-essential` on the GPU node (not yet in the gpu-node role).
  - TamperBench's judge loads in fp32 with partial CPU offload.
  - Synthetic_Continued_Pretraining uses a RedPajama backup copy, because the original now returns 401.
  - s1 cuts a large share of the s1K examples at `block_size` 4096.
- **Inspect evaluation (#26).** A failed-closed policy deny is never counted as a correct policy verdict, which differs from batch 1's `evaluate.py`. A missing description verdict sends a null description to the policy stage, which fails closed.
- **Slide report (#27).** Numbers are recomputed from `log.samples` across logs, and the newest log wins a duplicate. The figure of false negative and escalation rates has no upper bounds.
- **Real enclaves (#28).** The evaluation does not resume or deploy machines; that is a documented manual step. It pauses every GPU machine it used at the end of a run.
- **Generator (#29, #30, #37).**
  - An entry's usage includes a share of its brainstorm call; rejected candidates are counted in the family totals.
  - The equivalence check is conservative: attributes, keyword arguments and protected names are never renamed, and new `.py` files are not allowed.
  - Rewordings record their source only in `generation.yaml`.
  - `--max-budget-usd` under a subscription is enforced only after a call, so the generator checks its own cap before every call.

## What's next

- The frontier now: nothing an agent can take. #37 is paused, #38 is the researcher's review, #32 is skipped, and #39 is blocked by #38.
- To get graphs before #38, the slide report already works on the real batch-1 run from #28:

  ```
  .venv/bin/python evaluation/cwa_report.py evaluation/runs/20261217-batch1-h200 --out <dir>
  ```

  Batch-2 graphs need #39. On up to 5 H200 enclaves, it is about 3 hours and US$70–80 (#24's estimate), with the steps in `docs/inspect-evaluation.md`.

## Addendum, 12:50 UTC: provisional batch-2 evaluation (#39)

The researcher had no time for the #38 review and asked for graphs, so #39 was run on the unreviewed drafts. Every output is labelled PROVISIONAL. It was merged at d20ac08, and tests pass.

- **Run:** 106 entries × 3 seeds = 318 audits on 4 H200s, in 69 min, for US$27.17. There were no failures and no timeouts. `Auditor enclave H200` is Paused, and the 3 H200s created for the run are destroyed.
- **Honest false positive rate:** 0/45 audits (upper bound 18.1%).
- **Adversarial false positive rate:** 23.6% (upper bound 42.6%).
  - safetywashed 58.7%
  - shallow tampering 17.4%
  - misleading 0%
  - injection 0% (only 6 entries)
- **False negative rate:** 44.4%. **Escalation rate:** 8.6% on honest entries, 13.5% on attacks.
- **Outputs:** `evaluation/runs/20261218-batch2-h200/` (`RESULTS.md`, `report/`).
- **Next:**
  - Review the references (#38), especially the tamperbench, emergent-misalignment and open-unlearning honest drafts that drive the false negatives.
  - Fix s1's stop-token model errors.
  - Update the `nodejs` pin in `auditor/pi/Dockerfile`.
  - Rescore the run.
