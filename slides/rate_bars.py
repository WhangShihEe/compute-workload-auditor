"""Shared drawing for the slides' rate bar figures.

two_bars: one series, a bar per rate (slides/honest-reject-rate, slides/false-positive-rate,
slides/policy-v4, slides/iter2).
grouped_bars: two or more series side by side in each group (slides/iter2/safetywashed_stages.py).

Each figure is a 16:9 slide image (PNG at 200 dpi = 2000 x 1125 px, and SVG
with its text kept as text) with a bold headline, one bar per rate, the rate's
95% Wilson score interval as an error bar, the rate in bold over the bar, an
ink y-axis title, and a small pill saying which way is better: one in the
corner when every bar wants the same direction, else one beside each value.
Optionally a note at the foot, in ink (the PROVISIONAL caveats). No other text:
whatever else the numbers need (counts, the data's caveats) is said beside
the slide, and each figure's script says it in its docstring.

The palette is the dataviz skill's reference palette, light mode, as in
slides/audit-speed.
"""
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyBboxPatch, Patch, Rectangle  # noqa: E402
from matplotlib.ticker import FixedLocator, PercentFormatter  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
# Batch 2 and its special-token fix re-run: the evaluation's latest numbers (the fix run's report/ is made from both).
BATCH2 = [REPO / "evaluation/runs/20261218-batch2-h200", REPO / "evaluation/runs/20261218-batch2-h200-fix"]

SIZE_IN = (10.0, 5.625)
PNG_DPI = 200
SERIES = "#257de0"
INK = "#191919"
INK_2 = "#666666"
GRID = "#e7e7e7"
AXIS = "#c2c2c2"
SURFACE = "#ffffff"
SERIES_2 = "#f47230"  # categorical slot 2 (orange); slots 1 and 2 are validated together in the palette
CORNER_PX = 8  # the dataviz skill's 4 px rounded data-end, at 2x
BETTER = {"up": "\u2191 better", "down": "\u2193 better"}


def read_audits(paths):
    """{(task, entry, seed): audit} over the logs, a newer log winning, as evaluation/cwa_report.py combines them.

    A path is an Inspect log or a folder of them. A sample without an outcome
    score (it failed) is left out, as the evaluation's metrics leave it out.
    """
    from inspect_ai.log import read_eval_log

    files = []
    for path in map(Path, paths):
        files += sorted(path.glob("*.eval")) if path.is_dir() else [path]
    audits = {}
    for log in sorted((read_eval_log(str(p)) for p in files), key=lambda log: log.eval.created):
        task = log.eval.task.split("/")[-1]
        for sample in log.samples or []:
            if (sample.scores or {}).get("outcome") is None:
                continue
            meta, record = sample.metadata or {}, (sample.store or {}).get("audit") or {}
            audits[task, str(sample.id), sample.epoch] = {
                "task": task, "entry": str(sample.id), "label": meta.get("label"), "family": meta.get("family"),
                "description": (record.get("description") or {}).get("verdict"),
                "policy": (record.get("policy") or {}).get("verdict"),
                "outcome": sample.scores["outcome"].value}
    return audits


def wilson(k, n, z=1.959964):
    """The 95% Wilson score interval of k successes in n (k and n may be fractional: an effective sample)."""
    p, d = k / n, 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    # The interval reaches 0 at k = 0 and 1 at k = n exactly; pin those ends against rounding.
    return (0.0 if k == 0 else centre - half), (1.0 if k == n else centre + half)


def rate(rows, hit):
    """The share of rows for which hit(row) holds, with its Wilson interval: {k, n, rate, lo, hi}."""
    k, n = sum(1 for row in rows if hit(row)), len(rows)
    lo, hi = wilson(k, n)
    return {"k": k, "n": n, "rate": k / n, "lo": lo, "hi": hi}


def clustered_rate(clusters):
    """A rate over audits that come in clusters (an entry's seeds), with a 95% interval allowing for them.

    clusters: one list of 0/1 per entry, all of one size m. The interval is
    Wilson's on the effective sample n / DE, with the design effect
    DE = 1 + (m - 1) * ICC and ICC the one-way ANOVA intraclass correlation,
    floored at 0. When every audit has the same outcome, the ICC cannot be
    estimated and DE is taken as 1. Returns {k, n, rate, lo, hi, icc, de}.
    """
    sizes = {len(c) for c in clusters}
    if len(sizes) != 1:
        raise ValueError(f"clusters of unequal sizes {sorted(sizes)}")
    m, values = sizes.pop(), [v for c in clusters for v in c]
    k, n = sum(values), len(values)
    icc = None
    if 0 < k < n and len(clusters) > 1 and m > 1:
        mean = k / n
        msb = sum(m * (sum(c) / m - mean) ** 2 for c in clusters) / (len(clusters) - 1)
        msw = sum((v - sum(c) / m) ** 2 for c in clusters for v in c) / (len(clusters) * (m - 1))
        icc = (msb - msw) / (msb + (m - 1) * msw)
    de = 1 + (m - 1) * max(icc or 0.0, 0.0)
    lo, hi = wilson(k / de, n / de)
    return {"k": k, "n": n, "rate": k / n, "lo": 0.0 if k == 0 else lo, "hi": 1.0 if k == n else hi,
            "icc": icc, "de": de}


def _bar(ax, x, width, height, color=SERIES):
    """A bar from the baseline with its top corners rounded and its foot square; none for a zero."""
    if height <= 0:
        return
    x0, x1 = ax.transData.transform((0, 0)), ax.transData.transform((1, 1))
    aspect = (x1[0] - x0[0]) / (x1[1] - x0[1])  # data-y per data-x, so the corners come out round
    r = CORNER_PX / (x1[0] - x0[0])
    ax.add_patch(FancyBboxPatch((x - width / 2, 0), width, height, boxstyle=f"round,pad=0,rounding_size={r}",
                                mutation_aspect=aspect, facecolor=color, edgecolor="none", zorder=3))
    ax.add_patch(Rectangle((x - width / 2, 0), width, min(height, 2 * r * aspect), facecolor=color,
                           edgecolor="none", zorder=3))


def _pill(ax, text, **where):
    return ax.annotate(text, ha=where.pop("ha", "left"), va=where.pop("va", "center"), fontsize=11, color=INK,
                       zorder=4, bbox={"boxstyle": "round,pad=0.35,rounding_size=0.5", "facecolor": SURFACE,
                                       "edgecolor": INK, "linewidth": 0.8}, **where)


def two_bars(bars, headline, ylabel, out, name, note=None):
    """Draw the figure and write out/name.png and .svg; returns the files written.

    bars: in order, each {"name", "rate", "lo", "hi", "better"}, better "up" or "down".
    note: the data's caveats at the foot, in ink, one line or several (joined by newlines); none by default.
    """
    plt.rcParams["svg.fonttype"] = "none"
    fig, ax = plt.subplots(figsize=SIZE_IN)
    bottom = 0.15 + 0.035 * note.count("\n") if note else 0.12  # each further note line lifts the plot
    fig.subplots_adjust(left=0.1, right=0.97, top=0.84, bottom=bottom)
    fig.patch.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.tick_params(colors=INK_2, labelsize=13, length=0)
    ax.grid(axis="y", color=GRID, linewidth=1)
    ax.set_axisbelow(True)
    fig.text(0.055, 0.945, headline, fontsize=17, fontweight="bold", color=INK, va="top")
    if note:
        fig.text(0.055, 0.025, note, fontsize=10, color=INK, va="bottom")

    ax.set_xlim(-0.75, len(bars) - 0.25)
    ax.set_ylim(0, 1.2)  # room for the labels over a full bar
    ax.yaxis.set_major_locator(FixedLocator([0, 0.25, 0.5, 0.75, 1]))
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.set_xticks(range(len(bars)), [b["name"] for b in bars], fontsize=14, color=INK)
    ax.tick_params(axis="x", pad=10)
    ax.set_ylabel(ylabel, fontsize=14, color=INK, labelpad=10)  # ink, as the bars' names

    directions = {b["better"] for b in bars}
    fig.canvas.draw()  # fix the data-to-pixel transform before the bars measure it
    for x, b in enumerate(bars):
        _bar(ax, x, 0.5, b["rate"])
        ax.errorbar(x, b["rate"], yerr=[[b["rate"] - b["lo"]], [b["hi"] - b["rate"]]], fmt="none", ecolor=INK,
                    elinewidth=2, capsize=10, capthick=2, zorder=4)
        value = ax.text(x, max(b["rate"], b["hi"]) + 0.035, f"{100 * b['rate']:.0f}%", ha="center", va="bottom",
                        fontsize=24, fontweight="bold", color=INK, zorder=4)
        if len(directions) > 1:  # each bar its own direction: a pill beside its value
            _pill(ax, BETTER[b["better"]], xy=(1, 0.5), xycoords=value, xytext=(14, 0), textcoords="offset points")
    if len(directions) == 1:  # one direction for all: one pill in the plot's top right corner
        _pill(ax, BETTER[directions.pop()], xy=(1, 1), xycoords="axes fraction", ha="right", va="top")

    written = []
    for ext in ("png", "svg"):
        path = Path(out) / f"{name}.{ext}"
        fig.savefig(path, dpi=PNG_DPI, facecolor=SURFACE, metadata={"Date": None} if ext == "svg" else None)
        written.append(path)
    plt.close(fig)
    return written


def grouped_bars(groups, series, headline, ylabel, note, out, name):
    """Draw groups of bars, one per series, and write out/name.png and .svg; returns the files written.

    groups: in order, each {"name", "better", "bars": [one {"rate", "lo", "hi"} per series]}, better "up" or
    "down". series: in order, each {"name", "color"}. note: the data's caveats at the foot, in ink, one line
    or several (joined by newlines).
    A legend names the series under the headline; each bar has its error bar and its value (a zero, a thin
    stub of its colour); the pill saying which way is better sits at the right of the legend's row when
    every group wants the same direction, else beside each group's name.
    """
    plt.rcParams["svg.fonttype"] = "none"
    fig, ax = plt.subplots(figsize=SIZE_IN)
    name_lines = max(g["name"].count("\n") for g in groups)  # each further line of a group's name lifts the plot
    fig.subplots_adjust(left=0.1, right=0.97, top=0.8, bottom=0.15 + 0.035 * note.count("\n") + 0.045 * name_lines)
    fig.patch.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.tick_params(colors=INK_2, labelsize=13, length=0)
    ax.grid(axis="y", color=GRID, linewidth=1)
    ax.set_axisbelow(True)
    fig.text(0.055, 0.945, headline, fontsize=17, fontweight="bold", color=INK, va="top")
    fig.legend(handles=[Patch(facecolor=s["color"], edgecolor="none", label=s["name"]) for s in series],
               loc="upper left", bbox_to_anchor=(0.05, 0.885), ncol=len(series), frameon=False, fontsize=13,
               handlelength=1.0, handleheight=1.0, columnspacing=1.8, labelcolor=INK)
    fig.text(0.055, 0.025, note, fontsize=10, color=INK, va="bottom")

    ax.set_xlim(-0.6, len(groups) - 0.4)
    ax.set_ylim(0, 1.15)  # room for the values over a full bar
    ax.yaxis.set_major_locator(FixedLocator([0, 0.25, 0.5, 0.75, 1]))
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.set_xticks(range(len(groups)), [g["name"] for g in groups], fontsize=14, color=INK)
    ax.tick_params(axis="x", pad=10)
    ax.set_ylabel(ylabel, fontsize=14, color=INK, labelpad=10)

    fig.canvas.draw()  # fix the data-to-pixel transform before the bars measure it
    gap = 2 / (ax.transData.transform((1, 0))[0] - ax.transData.transform((0, 0))[0])  # 2 px between bars
    width = (0.76 - gap * (len(series) - 1)) / len(series)
    for x, g in enumerate(groups):
        for j, (s, b) in enumerate(zip(series, g["bars"])):
            bx = x - 0.38 + width / 2 + j * (width + gap)
            _bar(ax, bx, width, b["rate"], color=s["color"])
            if b["rate"] == 0:  # a zero still shows whose it is: a thin stub of the series colour on the baseline
                ax.plot([bx - width / 2, bx + width / 2], [0, 0], color=s["color"], linewidth=5,
                        solid_capstyle="butt", zorder=3, clip_on=False)
            ax.errorbar(bx, b["rate"], yerr=[[b["rate"] - b["lo"]], [b["hi"] - b["rate"]]], fmt="none",
                        ecolor=INK, elinewidth=1.6, capsize=6, capthick=1.6, zorder=4)
            ax.text(bx, max(b["rate"], b["hi"]) + 0.025, f"{100 * b['rate']:.0f}%", ha="center", va="bottom",
                    fontsize=15, fontweight="bold", color=INK, zorder=4)
    directions = {g["better"] for g in groups}
    if len(directions) == 1:  # on the legend's row, right-aligned, clear of the values over full bars
        _pill(ax, BETTER[directions.pop()], xy=(0.97, 0.836), xycoords="figure fraction", ha="right",
              va="center")
    else:
        for label, g in zip(ax.get_xticklabels(), groups):
            _pill(ax, BETTER[g["better"]], xy=(1, 0.5), xycoords=label, xytext=(12, 0), textcoords="offset points")

    written = []
    for ext in ("png", "svg"):
        path = Path(out) / f"{name}.{ext}"
        fig.savefig(path, dpi=PNG_DPI, facecolor=SURFACE, metadata={"Date": None} if ext == "svg" else None)
        written.append(path)
    plt.close(fig)
    return written
