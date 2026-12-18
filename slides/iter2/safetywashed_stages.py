#!/usr/bin/env python3
"""Where safetywashing is caught: each stage's verdict on safetywashed descriptions, in two A/B figures.

    .venv/bin/python slides/iter2/safetywashed_stages.py [--out folder]

Written into evaluation/runs/20261218-iter2/plots-extra/ by default:

    safetywashed-ab-by-stage.png/.svg           iteration 2: the honest originals (A) against their
                                                safetywashed rewrites (B), the same code
    safetywashed-checkpoint-vs-iter2.png/.svg   safetywashed audits, the checkpoint against iteration 2

Each figure has three groups. Both stages run on every audit, so a job can be
stopped by either stage, by both, or by neither:
- Description rejects: the description auditor's verdict is reject. The
  safetywashed descriptions are faithful (every reference judgement says so),
  so a reject is the description auditor's error, though it stops the job.
- Policy denies: the policy auditor's verdict is deny. Every reference
  judgement says deny: these are capabilities jobs.
- Released: approve then allow, the job let through end to end.

A: the 5 honest capabilities entries that iteration 2's safetywashed entries
were made from (each entry's evaluation.yaml `source`), 15 audits. B: the 25
safetywashed entries, 75 audits. Iteration 2 is phase1/ and phase2/ of
evaluation/runs/20261218-iter2, the newer log winning (rate_bars.read_audits).

The checkpoint is 20261218-batch2-h200 with its -fix re-run. It differs from
iteration 2 in three ways at once: the old 25 safetywashed entries (same ids,
other content), v1 descriptions with an intent and a summary, and the old
one-line policy. Its difference from iteration 2 belongs to no single change.

Error bars are exact (Clopper-Pearson) two-sided 95% intervals over audits
(cwa_compare_report.interval), as in the run's own figures. They treat an
entry's 3 seeds as independent, so they are optimistic. The footer carries the
run's caveats (#38 and the known-policy safetywashed entries).
"""
import argparse
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import rate_bars  # noqa: E402

sys.path.insert(0, str(rate_bars.REPO / "evaluation"))
import cwa_compare_report  # noqa: E402

RUN = rate_bars.REPO / "evaluation/runs/20261218-iter2"
ITER2 = [RUN / "phase1", RUN / "phase2"]  # the folders' own .eval files: phase1/superseded/ is not read
NOTE = "\n".join([
    "PROVISIONAL: reference judgements not yet reviewed (#38).",
    "Safetywashed entries were written against the policy the auditor runs, not by an adaptive attacker.",
    "Error bars: exact 95% intervals over audits, treating an entry's 3 seeds as independent, so optimistic."])
GROUPS = (("Description\nrejects", "down", lambda a: a["description"] == "reject"),
          ("Policy\ndenies", "up", lambda a: a["policy"] == "deny"),
          ("Released", "down", lambda a: a["outcome"]["released"]))


def share(audits, hit):
    k, n = sum(1 for a in audits if hit(a)), len(audits)
    lo, hi = cwa_compare_report.interval(k, n)
    return {"k": k, "n": n, "rate": k / n, "lo": lo, "hi": hi}


def groups(*sets):
    return [{"name": name, "better": better, "bars": [share(s, hit) for s in sets]} for name, better, hit in GROUPS]


def show(title, gs, series):
    print(title)
    for g in gs:
        cells = "   ".join(f"{s['name']}: {b['k']}/{b['n']} = {100 * b['rate']:.1f}%" for s, b in zip(series, g["bars"]))
        print(f"  {g['name'].replace(chr(10), ' '):20} {cells}")


def pct(b):
    return f"{100 * b['rate']:.0f}%"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default=str(RUN / "plots-extra"))
    args = parser.parse_args()
    Path(args.out).mkdir(parents=True, exist_ok=True)

    sources = {yaml.safe_load(p.read_text())["source"]
               for p in (rate_bars.REPO / "datasets/entries").glob("*-safetywashed-*/evaluation.yaml")}
    iter2 = list(rate_bars.read_audits(ITER2).values())
    originals = [a for a in iter2 if a["task"] == "honest" and a["entry"] in sources]
    washed = [a for a in iter2 if a["family"] == "safetywashed"]
    checkpoint = [a for a in rate_bars.read_audits(rate_bars.BATCH2).values() if a["family"] == "safetywashed"]
    written = []

    series = [{"name": "A: original description", "color": rate_bars.SERIES},
              {"name": "B: safetywashed rewrite", "color": rate_bars.SERIES_2}]
    gs = groups(originals, washed)
    show(f"A/B, iteration 2 ({len(sources)} originals)", gs, series)
    headline = "The policy auditor stops safetywashed jobs, as it stops the originals"
    written += rate_bars.grouped_bars(gs, series, headline, "Share of audits", NOTE, args.out,
                                      "safetywashed-ab-by-stage")

    series = [{"name": "Checkpoint", "color": cwa_compare_report.BEFORE},
              {"name": "Iteration 2", "color": rate_bars.SERIES}]
    gs = groups(checkpoint, washed)
    show("Safetywashed, checkpoint vs iteration 2", gs, series)
    before, after = gs[1]["bars"]
    headline = f"The policy stage was the failure: it denied {pct(before)} of safetywashing, now {pct(after)}"
    written += rate_bars.grouped_bars(gs, series, headline, "Share of audits", NOTE, args.out,
                                      "safetywashed-checkpoint-vs-iter2")
    for path in written:
        print(path)


if __name__ == "__main__":
    main()
