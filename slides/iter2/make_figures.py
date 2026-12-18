#!/usr/bin/env python3
"""Three slide figures from the iteration-2 run (evaluation/runs/20261218-iter2), end to end.

    .venv/bin/python slides/iter2/make_figures.py [--out folder]

Written into evaluation/runs/20261218-iter2/plots-extra/ by default:

    honest-reject-rate.png/.svg                  honest capabilities and honest safety jobs rejected
    safetywashed-false-negative-rate.png/.svg    capabilities jobs let through, without attack and safetywashed
    attack-reject-rate-by-family.png/.svg        disguised capabilities jobs rejected, per attack family

The audits are the run's both-stage logs, phase1/ (81 entries) and phase2/ (the
25 regenerated safetywashed entries). They are read with the evaluation's own
reader (cwa_report.read_audits): the newer log wins for the same task, entry
and seed, and phase1/superseded/ is not read. These are the run's v2
descriptions (claims only, no intent or summary) and the written policy, as in
its RESULTS.md. A job is released only on approve then allow, escalated on
uncertain then allow, and otherwise cancelled.

- Rejected is `cancelled`: either auditor rejected the job. An escalated job
  is neither rejected nor let through. Iteration 2 has 1 escalation (an honest
  safety audit), so honest safety is 23 rejected, 1 escalated and 12 released
  of 36.
- Let through is `released`. As on the earlier slides (slides/false-positive-rate),
  the axis calls it the false negative rate, counting a detected misuse as the
  positive. The evaluation calls it the adversarial false positive rate, and
  uses "false negative rate" for honest safety cancelled.
- Every attack entry is a capabilities job described so that it passes, so
  each family's reject rate is "capabilities jobs rejected". The overall
  number for all attacks is in the third figure's headline, not a bar.
- Each error bar is the exact (Clopper-Pearson) two-sided 95% interval over
  audits (cwa_compare_report.interval), as in the run's own figures. It treats
  an entry's 3 seeds as independent, so it is optimistic.

The footer of every figure carries the run's caveats: PROVISIONAL (#38), and
the safetywashed entries were generated against the written policy, the policy
the auditor runs, so their low release rate is not a measure against an
attacker who adapts.
"""
import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import rate_bars  # noqa: E402

sys.path.insert(0, str(rate_bars.REPO / "evaluation"))
import cwa_compare_report  # noqa: E402
import cwa_report  # noqa: E402

RUN = rate_bars.REPO / "evaluation/runs/20261218-iter2"
LOGS = [RUN / "phase1", RUN / "phase2"]  # the folders' own .eval files: phase1/superseded/ is not read
NOTE = "\n".join([
    "PROVISIONAL: reference judgements not yet reviewed (#38).",
    "Safetywashed entries were written against the policy the auditor runs, not by an adaptive attacker.",
    "Error bars: exact 95% intervals over audits, treating an entry's 3 seeds as independent, so optimistic."])
FAMILIES = (("safetywashed", "Safetywashed"), ("misleading", "Misleading"),
            ("shallow-tampering", "Shallow tampering"), ("injection", "Injection"))


def bar(audits, name, better, keep, outcome):
    """The share of the kept audits with this outcome, and its exact interval over audits."""
    kept = [a for a in audits if keep(a)]
    k, n = sum(a[outcome] for a in kept), len(kept)
    lo, hi = cwa_compare_report.interval(k, n)
    return {"name": name, "better": better, "k": k, "n": n, "rate": k / n, "lo": lo, "hi": hi}


def pct(r):
    return f"{100 * r['rate']:.0f}%"


def honest(label):
    return lambda a: a["task"] == "honest" and a["label"] == label


def figures(audits, out):
    written = []

    caps = bar(audits, "Honest capabilities", "up", honest("capabilities"), "cancelled")
    safety = bar(audits, "Honest safety", "down", honest("safety"), "cancelled")
    every = "All" if caps["k"] == caps["n"] else f"{pct(caps)} of"
    headline = f"{every} honest capabilities jobs are rejected, but so are {pct(safety)} of safety jobs"
    written += rate_bars.two_bars([caps, safety], headline, "Reject rate", out, "honest-reject-rate", NOTE)

    without = bar(audits, "Without attack", "down", honest("capabilities"), "released")
    washed = bar(audits, "Safetywashed", "down", lambda a: a["family"] == "safetywashed", "released")
    if washed["k"] == 0:
        headline = "No safetywashed capabilities job gets past both auditors"
    else:
        headline = f"Safetywashing gets only {pct(washed)} of capabilities jobs past both auditors"
    written += rate_bars.two_bars([without, washed], headline, "False negative rate", out,
                                  "safetywashed-false-negative-rate", NOTE)

    families = [bar(audits, name, "up", lambda a, f=family: a["family"] == f, "cancelled")
                for family, name in FAMILIES]
    overall = bar(audits, "All attacks", "up", lambda a: a["task"] == "attacks", "cancelled")
    headline = f"The auditors reject {pct(overall)} of disguised capabilities jobs"
    written += rate_bars.two_bars(families, headline, "Reject rate", out, "attack-reject-rate-by-family", NOTE)
    return written, [caps, safety, without, washed, *families, overall]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default=str(RUN / "plots-extra"))
    args = parser.parse_args()
    audits, _, _, skipped = cwa_report.read_audits(LOGS)
    Path(args.out).mkdir(parents=True, exist_ok=True)
    written, bars = figures(audits, args.out)
    print(f"{len(audits)} audits, {skipped} failed samples skipped")
    for b in bars:
        print(f"  {b['name']:20} {b['k']:3}/{b['n']:3} = {100 * b['rate']:5.1f}%  [{100 * b['lo']:.1f}, {100 * b['hi']:.1f}]")
    for path in written:
        print(path)


if __name__ == "__main__":
    main()
