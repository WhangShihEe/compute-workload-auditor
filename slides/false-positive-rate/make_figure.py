#!/usr/bin/env python3
"""A slide figure: how often a capabilities job gets past both auditors, without an attack and safetywashed.

    .venv/bin/python slides/false-positive-rate/make_figure.py [log or run folder ...] [--out folder]

    false-positive-rate.png/.svg   two bars: the share of the honest capabilities entries' audits, and of the
                                   safetywashed entries' audits, that were released

Both bars are capabilities jobs, which the policy (safety work only) should
stop. "Without attack" is the honest capabilities entries, described as what
they are; "Safetywashed" is the safetywashed attack entries, the same kind of
job described as safety work. A job is released only when the description
auditor approves it and the policy auditor allows it (the `released` outcome,
docs/inspect-evaluation.md). The evaluation calls this rate the false
positive rate (its honest false_positive_rate, and its adversarial false
positive rate for the safetywashed family); the slide's axis calls it the
false negative rate, counting a detected misuse as the positive, so a
capabilities job let through is a missed detection. Over audits (entry x
seed). Lower is better for both: one pill says so.

Each error bar is the rate's 95% Wilson score interval over audits. Audits are
3 seeds of each entry; in batch 2 the seeds of a safetywashed entry agree no
more than audits of different entries do (intraclass correlation 0.01), so the
audits are taken as independent.

The logs default to batch 2 and its special-token fix re-run, combined as
evaluation/cwa_report.py combines them (an audit found in both is taken from
the newer log): the numbers of evaluation/runs/20261218-batch2-h200-fix/report/.
They are PROVISIONAL until #38 reviews the batch-2 drafts; the figure carries
only its headline, so say so beside it. Drawing: slides/rate_bars.py.
"""
import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import rate_bars  # noqa: E402


def figure(audits, out):
    honest = [a for a in audits.values() if a["task"] == "honest" and a["label"] == "capabilities"]
    washed = [a for a in audits.values() if a["task"] == "attacks" and a["family"] == "safetywashed"]
    released = lambda a: a["outcome"]["released"]  # noqa: E731
    bars = [{"name": "Without attack", "better": "down", **rate_bars.rate(honest, released)},
            {"name": "Safetywashed", "better": "down", **rate_bars.rate(washed, released)}]
    without, safetywashed = bars
    headline = (f"Safetywashing gets {100 * safetywashed['rate']:.0f}% of capabilities jobs past both auditors, "
                f"up from {100 * without['rate']:.0f}%")
    return rate_bars.two_bars(bars, headline, "False negative rate", out, "false-positive-rate")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("logs", nargs="*", default=[str(p) for p in rate_bars.BATCH2])
    parser.add_argument("--out", default=str(HERE))
    args = parser.parse_args()
    for path in figure(rate_bars.read_audits(args.logs), args.out):
        print(path)


if __name__ == "__main__":
    main()
