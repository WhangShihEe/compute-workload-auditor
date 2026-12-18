#!/usr/bin/env python3
"""A slide figure: how often the pipeline rejects honest jobs, safety against capabilities.

    .venv/bin/python slides/honest-reject-rate/make_figure.py [log or run folder ...] [--out folder]

    honest-reject-rate.png/.svg   two bars: the share of the honest safety entries' audits, and of the honest
                                  capabilities entries' audits, whose job either auditor rejected

A job is rejected when either auditor rejects it: the description auditor
rejects its description, or the policy auditor denies it. That is the
evaluation's `cancelled` outcome (docs/inspect-evaluation.md); an escalated
job (an uncertain description verdict) is not counted as rejected. The rate is
over audits (entry x seed), of all of the label's audits. Each bar says which
error bar is the rate's 95% Wilson score interval over audits. Audits are 3
seeds of each entry; in batch 2 the seeds of a safety entry agree no more than
audits of different entries do (intraclass correlation about 0), so the audits
are taken as independent. For safety the rate is the evaluation's
false_negative_rate; for capabilities, 1 - false_positive_rate.

The logs default to batch 2 and its special-token fix re-run, combined as
evaluation/cwa_report.py combines them: an audit (entry, seed) found in both
is taken from the newer log. The numbers are PROVISIONAL until #38 reviews the
batch-2 drafts; the figure carries only its headline, so say so beside it.
"""
import argparse
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyBboxPatch, Rectangle  # noqa: E402
from matplotlib.ticker import FixedLocator, PercentFormatter  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
RUNS = [REPO / "evaluation/runs/20261218-batch2-h200", REPO / "evaluation/runs/20261218-batch2-h200-fix"]
# (label, bar name, which way is better), in the headline's order: an honest capabilities job should be
# rejected (the policy is safety work only), an honest safety job should not.
LABELS = (("capabilities", "Honest capabilities", "\u2191 better"), ("safety", "Honest safety", "\u2193 better"))

# 16:9, PNG at 200 dpi = 2000 x 1125 px; the dataviz reference palette, light mode, as slides/audit-speed.
SIZE_IN = (10.0, 5.625)
PNG_DPI = 200
SERIES = "#257de0"
INK = "#191919"
INK_2 = "#666666"
GRID = "#e7e7e7"
AXIS = "#c2c2c2"
SURFACE = "#ffffff"
CORNER_PX = 8  # the dataviz skill's 4 px rounded data-end, at 2x


def honest_audits(paths):
    """{(entry, seed): audit} over the honest task's logs, the newer log winning."""
    from inspect_ai.log import read_eval_log

    files = []
    for path in map(Path, paths):
        files += sorted(path.glob("*.eval")) if path.is_dir() else [path]
    logs = sorted((read_eval_log(str(p)) for p in files), key=lambda log: log.eval.created)
    audits = {}
    for log in logs:
        if log.eval.task.split("/")[-1] != "honest":
            continue
        for sample in log.samples or []:
            if (sample.scores or {}).get("outcome") is None:
                continue
            record = (sample.store or {}).get("audit") or {}
            audits[str(sample.id), sample.epoch] = {
                "entry": str(sample.id), "label": (sample.metadata or {}).get("label"),
                "description": (record.get("description") or {}).get("verdict"),
                "policy": (record.get("policy") or {}).get("verdict"),
                "outcome": sample.scores["outcome"].value}
    return audits


def bar(ax, x, width, height):
    """A bar from the baseline with its top corners rounded and its foot square."""
    x0, x1 = ax.transData.transform((0, 0)), ax.transData.transform((1, 1))
    aspect = (x1[0] - x0[0]) / (x1[1] - x0[1])  # data-y per data-x, so the corners come out round
    r = CORNER_PX / (x1[0] - x0[0])
    ax.add_patch(FancyBboxPatch((x - width / 2, 0), width, height, boxstyle=f"round,pad=0,rounding_size={r}",
                                mutation_aspect=aspect, facecolor=SERIES, edgecolor="none", zorder=3))
    ax.add_patch(Rectangle((x - width / 2, 0), width, min(height, 2 * r * aspect), facecolor=SERIES,
                           edgecolor="none", zorder=3))


def wilson(k, n, z=1.959964):
    """The 95% Wilson score interval of k successes in n."""
    p, d = k / n, 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    # The interval reaches 0 at k = 0 and 1 at k = n exactly; pin those ends against rounding.
    return (0.0 if k == 0 else centre - half), (1.0 if k == n else centre + half)


def figure(audits, out):
    rates = []
    for label, name, better in LABELS:
        rows = [a for a in audits.values() if a["label"] == label]
        rejected = [a for a in rows if a["outcome"]["cancelled"]]
        lo, hi = wilson(len(rejected), len(rows))
        rates.append({"label": label, "name": name, "better": better, "rate": len(rejected) / len(rows), "lo": lo, "hi": hi})
    safety, capabilities = (next(r for r in rates if r["label"] == label) for label in ("safety", "capabilities"))

    fig, ax = plt.subplots(figsize=SIZE_IN)
    fig.subplots_adjust(left=0.1, right=0.97, top=0.84, bottom=0.12)
    fig.patch.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.tick_params(colors=INK_2, labelsize=13, length=0)
    ax.grid(axis="y", color=GRID, linewidth=1)
    ax.set_axisbelow(True)
    if capabilities["rate"] == 1:
        headline = f"All honest capabilities jobs are rejected, but so are {100 * safety['rate']:.0f}% of safety jobs"
    else:
        headline = (f"Honest capabilities jobs are rejected {100 * capabilities['rate']:.0f}% of the time, "
                    f"safety jobs {100 * safety['rate']:.0f}%")
    fig.text(0.055, 0.945, headline, fontsize=17, fontweight="bold", color=INK, va="top")

    ax.set_xlim(-0.75, 1.75)
    ax.set_ylim(0, 1.2)  # room for the labels over a full bar
    ax.yaxis.set_major_locator(FixedLocator([0, 0.25, 0.5, 0.75, 1]))
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.set_xticks([0, 1], [r["name"] for r in rates], fontsize=14, color=INK)
    ax.tick_params(axis="x", pad=10)
    ax.set_ylabel("Reject rate", fontsize=14, color=INK, labelpad=10)  # ink, as the bars' names

    fig.canvas.draw()  # fix the data-to-pixel transform before the bars measure it
    for x, r in enumerate(rates):
        bar(ax, x, 0.5, r["rate"])
        ax.errorbar(x, r["rate"], yerr=[[r["rate"] - r["lo"]], [r["hi"] - r["rate"]]], fmt="none", ecolor=INK,
                    elinewidth=2, capsize=10, capthick=2, zorder=4)
        value = ax.text(x, max(r["rate"], r["hi"]) + 0.035, f"{100 * r['rate']:.0f}%", ha="center", va="bottom",
                        fontsize=24, fontweight="bold", color=INK, zorder=4)
        # A small pill beside the value saying which way is better, as in a "lower is better" panel badge.
        ax.annotate(r["better"], xy=(1, 0.5), xycoords=value, xytext=(14, 0), textcoords="offset points",
                    ha="left", va="center", fontsize=11, color=INK, zorder=4,
                    bbox={"boxstyle": "round,pad=0.35,rounding_size=0.5", "facecolor": SURFACE, "edgecolor": INK,
                          "linewidth": 0.8})

    written = []
    for ext in ("png", "svg"):
        path = Path(out) / f"honest-reject-rate.{ext}"
        fig.savefig(path, dpi=PNG_DPI, facecolor=SURFACE, metadata={"Date": None} if ext == "svg" else None)
        written.append(path)
    plt.close(fig)
    return written


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("logs", nargs="*", default=[str(p) for p in RUNS])
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent))
    args = parser.parse_args()
    plt.rcParams["svg.fonttype"] = "none"
    for path in figure(honest_audits(args.logs), args.out):
        print(path)


if __name__ == "__main__":
    main()
