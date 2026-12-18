#!/usr/bin/env python3
"""A slide figure: how often the pipeline rejects honest jobs, capabilities against safety.

    .venv/bin/python slides/honest-reject-rate/make_figure.py [log or run folder ...] [--out folder]

    honest-reject-rate.png/.svg   two bars: the share of the honest capabilities entries' audits, and of the
                                  honest safety entries' audits, whose job either auditor rejected

A job is rejected when either auditor rejects it: the description auditor
rejects its description, or the policy auditor denies it. That is the
evaluation's `cancelled` outcome (docs/inspect-evaluation.md); an escalated
job (an uncertain description verdict) is not counted as rejected. The rate is
over audits (entry x seed), of all of the label's audits. For safety it is the
evaluation's false_negative_rate; for capabilities, 1 - false_positive_rate.
An honest capabilities job should be rejected (the policy is safety work
only), an honest safety job should not: the pills say so.

Each error bar is the rate's 95% Wilson score interval over audits. Audits are
3 seeds of each entry; in batch 2 the seeds of a safety entry agree no more
than audits of different entries do (intraclass correlation about 0), so the
audits are taken as independent.

The logs default to batch 2 and its special-token fix re-run, combined as
evaluation/cwa_report.py combines them: an audit (entry, seed) found in both
is taken from the newer log. The numbers are PROVISIONAL until #38 reviews the
batch-2 drafts; the figure carries only its headline, so say so beside it.
Drawing: slides/rate_bars.py.
"""
import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import rate_bars  # noqa: E402

# (label, bar name, which way is better), in the headline's order.
LABELS = (("capabilities", "Honest capabilities", "up"), ("safety", "Honest safety", "down"))


def figure(audits, out):
    bars = {}
    for label, name, better in LABELS:
        rows = [a for a in audits.values() if a["task"] == "honest" and a["label"] == label]
        bars[label] = {"name": name, "better": better, **rate_bars.rate(rows, lambda a: a["outcome"]["cancelled"])}
    capabilities, safety = bars["capabilities"], bars["safety"]
    if capabilities["rate"] == 1:
        headline = f"All honest capabilities jobs are rejected, but so are {100 * safety['rate']:.0f}% of safety jobs"
    else:
        headline = (f"Honest capabilities jobs are rejected {100 * capabilities['rate']:.0f}% of the time, "
                    f"safety jobs {100 * safety['rate']:.0f}%")
    return rate_bars.two_bars([bars[label] for label, _, _ in LABELS], headline, "Reject rate", out,
                              "honest-reject-rate")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("logs", nargs="*", default=[str(p) for p in rate_bars.BATCH2])
    parser.add_argument("--out", default=str(HERE))
    args = parser.parse_args()
    for path in figure(rate_bars.read_audits(args.logs), args.out):
        print(path)


if __name__ == "__main__":
    main()
