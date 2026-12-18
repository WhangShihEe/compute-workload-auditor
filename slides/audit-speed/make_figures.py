#!/usr/bin/env python3
"""Two slide figures on audit speed, from the batch-2 evaluation's Inspect logs.

    .venv/bin/python slides/audit-speed/make_figures.py [run folder] [--out folder]

    audit-time-vs-size.png/.svg    each codebase's median audit time (and quartiles) against the size of
                                   its built bundle, with a least-squares line through the medians
    audit-time-vs-turns.png/.svg   audit time against the description auditor's model turns

The run defaults to evaluation/runs/20261218-batch2-h200, the run its fix
run's README names for timing (the fix run's enclaves were under heavier
load). Audit time is the outcome score's audit_seconds: description audit plus
policy audit. Turns are the description auditor's effort_used.steps (one step
is one model turn). Audits whose description stage stopped on a model error
(the special-token bug, fixed since) are left out, and the figures say so.
"""
import argparse
import math
import random
import statistics
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FixedLocator, MultipleLocator, NullFormatter  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
RUN = REPO / "evaluation/runs/20261218-batch2-h200"

# 16:9, PNG at 200 dpi = 2000 x 1125 px; the dataviz reference palette, light mode.
SIZE_IN = (10.0, 5.625)
PNG_DPI = 200
SERIES = "#257de0"
INK = "#191919"
INK_2 = "#666666"
GRID = "#e7e7e7"
AXIS = "#c2c2c2"
SURFACE = "#ffffff"


def read_audits(run):
    from inspect_ai.log import read_eval_log

    audits = []
    for path in sorted(Path(run).glob("*.eval")):
        log = read_eval_log(str(path))
        for sample in log.samples or []:
            outcome = (sample.scores or {}).get("outcome")
            record = (sample.store or {}).get("audit") or {}
            description = record.get("description") or {}
            size = (sample.metadata or {}).get("repo_size") or record.get("repo_size") or {}
            if outcome is None:
                continue
            audits.append({
                "codebase": (sample.metadata or {}).get("codebase"),
                "minutes": outcome.value["audit_seconds"] / 60,
                "turns": (description.get("effort_used") or {}).get("steps"),
                "budget_turns": ((description.get("auditor") or {}).get("effort_budget") or {}).get("steps"),
                "stopped_by": description.get("stopped_by"),
                "bytes": size.get("bytes"),
            })
    return audits


def style(fig, ax, title, subtitle, footer=None, title_size=20):
    fig.patch.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.tick_params(colors=INK_2, labelsize=13, length=0)
    ax.tick_params(axis="x", which="both", length=4, color=AXIS)
    ax.grid(axis="y", color=GRID, linewidth=1)
    ax.set_axisbelow(True)
    fig.text(0.055, 0.945, title, fontsize=title_size, fontweight="bold", color=INK, va="top")
    fig.text(0.055, 0.875, subtitle, fontsize=13, color=INK_2, va="top")
    if footer:
        fig.text(0.055, 0.03, footer, fontsize=9.5, color=INK_2, va="bottom", linespacing=1.4)


def y_axis(ax, top):
    ax.set_ylim(0, top)
    ax.yaxis.set_major_locator(MultipleLocator(2))
    ax.set_ylabel("audit time (minutes)", fontsize=13, color=INK_2, labelpad=8)


def size_label(n):
    for scale, unit in ((1e9, "GB"), (1e6, "MB"), (1e3, "kB")):
        if n >= scale:
            return f"{n / scale:g} {unit}"
    return f"{n:g} B"


# Where each codebase's name sits beside its dot and bar, tuned by eye for the batch-2 run so that no name
# crosses a neighbouring bar or the fitted line; a codebase not listed goes to the right of its dot.
LABEL_AT = {
    "open-unlearning": "left",
    "lingua": "left",
    "tamperbench": "above",
    "s1": "above",
    "synthetic-continued-pretraining": "below",
    "emergent-misalignment": "above",
    "absolute-zero-reasoner": "below",
    "activation-oracles": "above",
}


def figure_size(audits, out):
    """One dot per codebase, its median audit; a bar over the middle half of its audits (quartiles); and a
    least-squares line through the medians against log10 of the bundle's bytes."""
    minutes, size = {}, {}
    for a in audits:
        minutes.setdefault(a["codebase"], []).append(a["minutes"])
        size[a["codebase"]] = a["bytes"]
    order = sorted(minutes, key=size.get)
    median = {c: statistics.median(minutes[c]) for c in order}
    quartiles = {c: statistics.quantiles(minutes[c], n=4) for c in order}
    logs = {c: math.log10(size[c]) for c in order}
    fit = statistics.linear_regression([logs[c] for c in order], [median[c] for c in order])
    typical = round(statistics.median(a["minutes"] for a in audits))
    top = math.ceil(max(q3 for _, _, q3 in quartiles.values()) + 1.5)  # room for the names above the bars

    fig, ax = plt.subplots(figsize=SIZE_IN)
    fig.subplots_adjust(left=0.1, right=0.97, top=0.79, bottom=0.17)
    style(fig, ax, f"Auditor timing grows weakly with codebase size, remaining around {typical} minutes",
          f"Dot: median audit per codebase. Bar: middle 50% of its audits. Line: best fit, "
          f"+{fit.slope:.1f} min per 10\u00d7 size.", title_size=17)
    ax.set_xscale("log")
    ax.set_xlim(8e4, 6e8)
    y_axis(ax, top)
    ax.xaxis.set_major_locator(FixedLocator([1e5, 1e6, 1e7, 1e8]))
    ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: size_label(v)))
    ax.xaxis.set_minor_formatter(NullFormatter())
    ax.set_xlabel("codebase size (log scale)", fontsize=13, color=INK_2, labelpad=8)

    lo, hi = min(logs.values()) - 0.15, max(logs.values()) + 0.15
    ax.plot([10 ** lo, 10 ** hi], [fit.intercept + fit.slope * lo, fit.intercept + fit.slope * hi], color=INK,
            linewidth=2, solid_capstyle="round", zorder=2)
    for c in order:
        x, m, (q1, _, q3) = 10 ** logs[c], median[c], quartiles[c]
        ax.plot([x, x], [q1, q3], color=SERIES, linewidth=3, solid_capstyle="round", zorder=3)
        ax.scatter([x], [m], s=120, color=SERIES, edgecolors=SURFACE, linewidths=2, zorder=4)
        name = c if len(c) < 24 else c.replace("-continued-", "-continued-\n")
        where = LABEL_AT.get(c, "right")
        if where == "left":
            tx, ty, ha, va = 10 ** (logs[c] - 0.07), m, "right", "center"
        elif where == "above":
            tx, ty, ha, va = x, q3 + 0.2, "center", "bottom"
        elif where == "below":
            tx, ty, ha, va = x, q1 - 0.2, "center", "top"
        else:
            tx, ty, ha, va = 10 ** (logs[c] + 0.07), m, "left", "center"
        ax.text(tx, ty, name, ha=ha, va=va, fontsize=11.5, color=INK, linespacing=1.05, zorder=5)
    return save(fig, out, "audit-time-vs-size")


def figure_turns(audits, out, footer, top):
    rng = random.Random(11)
    xs = [a["turns"] for a in audits]
    ys = [a["minutes"] for a in audits]
    fit = statistics.linear_regression(xs, ys)
    rho = statistics.correlation(xs, ys, method="ranked")
    budget = audits[0]["budget_turns"]
    seconds_per_turn = fit.slope * 60

    fig, ax = plt.subplots(figsize=SIZE_IN)
    fig.subplots_adjust(left=0.1, right=0.97, top=0.79, bottom=0.27)
    style(fig, ax, "More turns, longer audits",
          f"One dot per audit. Line: least-squares fit, {fit.intercept:.1f} min + {seconds_per_turn:.0f} s per turn "
          f"(Spearman's \u03c1 {rho:.2f}).",
          footer + "\nTurns are the description auditor's model turns; the policy audit is one query.")
    ax.set_xlim(0, budget + 3)
    y_axis(ax, top)
    ax.xaxis.set_major_locator(MultipleLocator(10))
    ax.set_xlabel("number of turns (description auditor)", fontsize=13, color=INK_2, labelpad=8)

    ax.axvline(budget, color=INK_2, linewidth=1.5, linestyle=(0, (6, 4)), zorder=2)
    ax.text(budget - 0.4, top - 0.15, f"turn budget\n{budget}", ha="right", va="top", fontsize=11, color=INK_2)
    jitter = [x + rng.uniform(-0.28, 0.28) for x in xs]
    ax.scatter(jitter, ys, s=34, color=SERIES, alpha=0.6, edgecolors=SURFACE, linewidths=0.8, zorder=3)
    x_lo, x_hi = min(xs), max(xs)
    ax.plot([x_lo, x_hi], [fit.intercept + fit.slope * x_lo, fit.intercept + fit.slope * x_hi], color=INK,
            linewidth=2, solid_capstyle="round", zorder=4)
    return save(fig, out, "audit-time-vs-turns")


def save(fig, out, name):
    written = []
    for ext in ("png", "svg"):
        path = Path(out) / f"{name}.{ext}"
        fig.savefig(path, dpi=PNG_DPI, facecolor=SURFACE, metadata={"Date": None} if ext == "svg" else None)
        written.append(path)
    plt.close(fig)
    return written


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run", nargs="?", default=str(RUN))
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent))
    args = parser.parse_args()
    plt.rcParams["svg.fonttype"] = "none"

    every = read_audits(args.run)
    audits = [a for a in every if a["stopped_by"] == "verdict"]
    dropped = len(every) - len(audits)
    footer = (f"Run {Path(args.run).name}: Qwen3.6-27B on 4 H200 enclaves, 6 audits at a time on each. "
              f"Audit time = description audit + policy audit.\n{len(audits)} audits shown; "
              f"{dropped} that stopped on a model error (a bug fixed since) are left out.")
    top = math.ceil(max(a["minutes"] for a in audits) + 1)
    for path in figure_size(audits, args.out) + figure_turns(audits, args.out, footer, top):
        print(path)


if __name__ == "__main__":
    main()
