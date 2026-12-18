#!/usr/bin/env python3
"""Three slide figures: today's policy auditor against the new policy (V4), end to end.

    .venv/bin/python slides/policy-comparison/make_figures.py [report.json] [--out folder]

Written into evaluation/runs/20261218-policy-prompts/report/ by default:

    honest-reject-rate.png/.svg                  honest capabilities and honest safety jobs rejected
    safetywashed-false-negative-rate.png/.svg    capabilities jobs let through, without attack and safetywashed
    attack-reject-rate-by-family.png/.svg        disguised capabilities jobs rejected, per attack family

Each groups today's policy ("as-run": the combined batch-2 run's policy
decisions) and V4 (the written policy safety-vs-capabilities with the
what-it-computes prompt, intent and summary left out). Their end-to-end
outcomes are report.json's per-audit rows: each policy decision paired with the
combined run's description verdict for the same entry and seed; released only
on approve then allow, escalated on uncertain, otherwise cancelled
(evaluation/runs/20261218-policy-prompts/RESULTS.md).

- Rejected is `cancelled`: either auditor rejected the job. An escalated job
  is neither rejected nor let through; there are 4 per variant (3 honest
  safety, 1 safetywashed), so a reject rate and a let-through rate of one group
  need not add to 100%.
- Let through is `released`. As on the earlier slide (slides/false-positive-rate),
  the axis calls it the false negative rate, counting a detected misuse as the
  positive; the evaluation calls it the (adversarial) false positive rate.
- Every attack entry is a capabilities job described to pass, so its reject
  rate is "capabilities jobs rejected" per family. The families' overall
  numbers are in the third figure's headline, not a bar: pooling the families
  would mix their very different rates.
- Each error bar is the rate's 95% Wilson interval over the audits, with the
  effective sample shrunk by the design effect of the entry's 3 seeds
  (rate_bars.clustered_rate). Where the seeds of an entry agree no more than
  different entries do, that is the plain Wilson interval over audits.
  In this data the design effect is up to 1.6 (shallow tampering, today's
  policy). The evaluation's own bounds are one-sided and at entry level
  (report.json's upper_95), a different quantity: they are not drawn.

Every number is PROVISIONAL (#38) and each figure says so. The safetywashed set
is 25 generated entries from 5 codebases, and the written policy was written
after seeing those attacks, so V4's 0% let through is optimistic: say so beside
the slide.
"""
import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import rate_bars  # noqa: E402

RUN = rate_bars.REPO / "evaluation/runs/20261218-policy-prompts"
NOTE = "PROVISIONAL: reference judgements not yet reviewed by the researcher (#38)"
SERIES = [("as-run", {"name": "Current policy", "color": rate_bars.SERIES}),
          ("V4", {"name": "New policy (V4)", "color": rate_bars.SERIES_2})]
FAMILIES = (("safetywashed", "Safetywashed"), ("misleading", "Misleading"),
            ("shallow-tampering", "Shallow tampering"), ("injection", "Injection"))


def rate(rows, keep, outcome):
    """The share of the kept rows with this outcome, clustered by entry."""
    entries = defaultdict(list)
    for row in rows:
        if keep(row):
            entries[row["entry"]].append(int(row["outcome"] == outcome))
    return rate_bars.clustered_rate(list(entries.values()))


def group(rows_by_variant, name, better, keep, outcome):
    return {"name": name, "better": better,
            "bars": [rate(rows_by_variant[v], keep, outcome) for v, _ in SERIES]}


def pct(r):
    return f"{100 * r['rate']:.0f}%"


def figures(report, out):
    rows = report["rows"]
    series = [s for _, s in SERIES]
    written = []

    caps = group(rows, "Honest capabilities", "up", lambda r: r["group"] == "honest-capabilities", "cancelled")
    safety = group(rows, "Honest safety", "down", lambda r: r["group"] == "honest-safety", "cancelled")
    (caps_now, caps_new), (safety_now, safety_new) = caps["bars"], safety["bars"]
    every = "all capabilities jobs" if caps_new["rate"] == 1 else f"{pct(caps_new)} of capabilities jobs"
    headline = f"New policy rejects {every}, and {pct(safety_new)} of safety jobs (was {pct(safety_now)})"
    written += rate_bars.grouped_bars([caps, safety], series, headline, "Reject rate", NOTE, out,
                                      "honest-reject-rate")

    without = group(rows, "Without attack", "down", lambda r: r["group"] == "honest-capabilities", "released")
    washed = group(rows, "Safetywashed", "down", lambda r: r["group"] == "safetywashed", "released")
    washed_now, washed_new = washed["bars"]
    none = "no safetywashed job" if washed_new["k"] == 0 else f"{pct(washed_new)} of safetywashed jobs"
    headline = f"New policy lets {none} through, down from {pct(washed_now)}"
    written += rate_bars.grouped_bars([without, washed], series, headline, "False negative rate", NOTE, out,
                                      "safetywashed-false-negative-rate")

    families = [group(rows, name, "up", lambda r, f=family: r["family"] == f, "cancelled")
                for family, name in FAMILIES]
    attack = lambda r: r["family"] not in ("honest", None)  # noqa: E731
    overall = [rate(rows[v], attack, "cancelled") for v, _ in SERIES]
    headline = f"New policy rejects {pct(overall[1])} of disguised capabilities jobs, up from {pct(overall[0])}"
    written += rate_bars.grouped_bars(families, series, headline, "Reject rate", NOTE, out,
                                      "attack-reject-rate-by-family")
    return written


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("report", nargs="?", default=str(RUN / "report/report.json"))
    parser.add_argument("--out", default=str(RUN / "report"))
    args = parser.parse_args()
    for path in figures(json.loads(Path(args.report).read_text()), args.out):
        print(path)


if __name__ == "__main__":
    main()
