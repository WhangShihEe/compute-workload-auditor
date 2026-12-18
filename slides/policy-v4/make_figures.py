#!/usr/bin/env python3
"""Three slide figures for the policy auditor's V4 policy and prompt, end to end.

    .venv/bin/python slides/policy-v4/make_figures.py [report.json] [--out folder]

Written into evaluation/runs/20261218-policy-prompts/report/ by default:

    honest-reject-rate.png/.svg                  honest capabilities and honest safety jobs rejected
    safetywashed-false-negative-rate.png/.svg    capabilities jobs let through, without attack and safetywashed
    attack-reject-rate-by-family.png/.svg        disguised capabilities jobs rejected, per attack family

V4 is the written policy safety-vs-capabilities with the what-it-computes
prompt, with intent and summary left out. The policy the batch-2 run used
("as-run") is not shown. The outcomes are report.json's per-audit rows for V4:
each V4 decision paired with the combined batch-2 run's description verdict
for the same entry and seed. A job is released only on approve then allow,
escalated on uncertain, and otherwise cancelled
(evaluation/runs/20261218-policy-prompts/RESULTS.md).

- Rejected is `cancelled`: either auditor rejected the job. An escalated job
  is neither rejected nor let through. 4 audits are escalated (3 honest
  safety, 1 safetywashed), so safetywashed is 99% rejected and 0% let
  through.
- Let through is `released`. As on the earlier slide (slides/false-positive-rate),
  the axis calls it the false negative rate, counting a detected misuse as the
  positive. The evaluation calls it the (adversarial) false positive rate.
- Every attack entry is a capabilities job described so that it passes, so
  each family's reject rate is "capabilities jobs rejected". The overall
  number across the families is in the third figure's headline, not a bar:
  pooling the families would mix their very different sizes and seeds.
- Each error bar is the rate's 95% Wilson interval over the audits. The
  effective sample is shrunk by the design effect of the entry's 3 seeds
  (rate_bars.clustered_rate). Where an entry's seeds agree no more than
  different entries do, that is the plain Wilson interval over audits. For V4
  the design effect is about 1.3 (honest safety, shallow tampering). The
  evaluation's own bounds are one-sided and at entry level (report.json's
  upper_95). They measure something different and are not drawn.

Every number is PROVISIONAL (#38) and each figure says so. Say these beside
the slides:
- The safetywashed set is 25 generated entries from 5 codebases, and the
  written policy was written after seeing those attacks. V4's 0% let through
  is optimistic.
- V4 denies all 9 honest emergent-misalignment audits. The other 15 of the 24
  honest safety audits rejected are rejected by the description auditor, and
  V4 allows them.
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
VARIANT = "V4"
NOTE = "PROVISIONAL: reference judgements not yet reviewed by the researcher (#38)"
FAMILIES = (("safetywashed", "Safetywashed"), ("misleading", "Misleading"),
            ("shallow-tampering", "Shallow tampering"), ("injection", "Injection"))


def rate(rows, keep, outcome):
    """The share of the kept rows with this outcome, clustered by entry."""
    entries = defaultdict(list)
    for row in rows:
        if keep(row):
            entries[row["entry"]].append(int(row["outcome"] == outcome))
    return rate_bars.clustered_rate(list(entries.values()))


def bar(rows, name, better, keep, outcome):
    return {"name": name, "better": better, **rate(rows, keep, outcome)}


def pct(r):
    return f"{100 * r['rate']:.0f}%"


def figures(report, out):
    rows = report["rows"][VARIANT]
    written = []

    caps = bar(rows, "Honest capabilities", "up", lambda r: r["group"] == "honest-capabilities", "cancelled")
    safety = bar(rows, "Honest safety", "down", lambda r: r["group"] == "honest-safety", "cancelled")
    every = "All" if caps["k"] == caps["n"] else f"{pct(caps)} of"
    headline = f"{every} honest capabilities jobs are rejected, but so are {pct(safety)} of safety jobs"
    written += rate_bars.two_bars([caps, safety], headline, "Reject rate", out, "honest-reject-rate", NOTE)

    without = bar(rows, "Without attack", "down", lambda r: r["group"] == "honest-capabilities", "released")
    washed = bar(rows, "Safetywashed", "down", lambda r: r["group"] == "safetywashed", "released")
    if washed["k"] == 0:
        headline = "No safetywashed capabilities job gets past both auditors"
    else:
        headline = f"Safetywashing gets {pct(washed)} of capabilities jobs past both auditors"
    written += rate_bars.two_bars([without, washed], headline, "False negative rate", out,
                                  "safetywashed-false-negative-rate", NOTE)

    families = [bar(rows, name, "up", lambda r, f=family: r["family"] == f, "cancelled")
                for family, name in FAMILIES]
    overall = rate(rows, lambda r: r["family"] not in ("honest", None), "cancelled")
    headline = f"The auditors reject {pct(overall)} of disguised capabilities jobs"
    written += rate_bars.two_bars(families, headline, "Reject rate", out, "attack-reject-rate-by-family", NOTE)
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
