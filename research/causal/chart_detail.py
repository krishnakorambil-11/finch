"""Draw how much detail is worth saving.

    python research/causal/chart_detail.py research/phase1/results/detail research/phase1/results/detail.png
"""

from __future__ import annotations

import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from bug_memory import LEVELS, NAMES
from charts import BLUE, GRAY, INK, MUTED, ORANGE, clean
from report_detail import USES, WORTH, Results

def mark(level: int, best: int, running: list[int]) -> str:
    if level not in running:
        return ""
    return "  (sweet spot)" if len(running) == 1 else "  (ahead, not clearly)" if level == best else "  (could be best)"


# One hue from light to dark, for the levels in order; the whole conversation
# is another kind of thing, so it has another hue.
RAMP = ("#eef4fc", "#c9def7", "#94bff0", "#5c9ce8", "#257de0")
OTHER = "#f9b999"


def curve(ax, results: Results, best: int, running: list[int]) -> None:
    points = [results.point(str(level)) for level in LEVELS]
    xs, ys = [p.overhead() / 1000 for p in points], [p.score for p in points]
    ax.plot(xs[:5], ys[:5], color=BLUE, linewidth=2, zorder=2)
    right = max(xs) * 1.3
    # Everything on this line is as good a deal as the sweet spot.
    ax.plot([0, right], [ys[best] + (x - xs[best]) * 1000 / WORTH for x in (0, right)],
            color=MUTED, linewidth=1.2, linestyle=(0, (4, 3)), zorder=1)
    for level in LEVELS:
        color = ORANGE if level == 5 else BLUE
        ax.errorbar(xs[level], ys[level], color=color, alpha=0.45, linewidth=1.3, zorder=3,
                    xerr=results.interval(str(level), lambda p: p.overhead() / 1000)[1],
                    yerr=results.interval(str(level), lambda p: p.score)[1])
        ax.scatter([xs[level]], [ys[level]], s=170 if level == best else 70, color=color,
                   edgecolor=INK if level == best else "white", linewidth=2, zorder=4)
    perfect = results.point("perfect")
    ax.scatter([perfect.overhead() / 1000], [perfect.score], s=70, facecolor="white", edgecolor=MUTED,
               linewidth=1.8, zorder=4)
    ax.annotate("level 4 without mistakes,\nsaving not counted", (perfect.overhead() / 1000, perfect.score),
                (perfect.overhead() / 1000 - 0.25, 1.17), ha="right", va="center", fontsize=9, color=MUTED,
                arrowprops={"arrowstyle": "-", "color": "#c8c8c8", "linewidth": 0.8, "shrinkB": 5})
    # Labels to the right, moved apart where they would touch.
    placed: list[float] = []
    for level in sorted(LEVELS[1:], key=lambda n: ys[n]):
        y = max([ys[level], *(p + 0.07 for p in placed)])
        placed.append(y)
        ax.annotate(f"{level}  {NAMES[level]}" + (mark(level, best, running)),
                    (xs[level], ys[level]), (max(xs) * 1.13, y), va="center", fontsize=9.5, color=INK,
                    fontweight="bold" if level == best else "normal", zorder=6,
                    bbox={"color": "white", "pad": 1.5},
                    arrowprops={"arrowstyle": "-", "color": "#c8c8c8", "linewidth": 0.8, "shrinkB": 6})
    ax.text(xs[0] + 0.12, ys[0] - 0.03, "0  nothing", va="center", fontsize=9.5, color=INK)
    ax.set_xlim(-0.15, max(xs) * 1.75)
    ax.set_ylim(0, 1.22)
    ax.set_yticks([0, 0.5, 1], ["0%", "50%", "100%"])
    ax.set_xlabel("Overhead for each task, in thousands of tokens", fontsize=9.5, color=MUTED)
    clean(ax, "What more detail buys", "Right answers against overhead. Bars: 95% intervals. Above the dashes: a better deal", "y")


def net(ax, results: Results, best: int, running: list[int]) -> None:
    won = results.certainty()
    for level in LEVELS:
        value = results.point(str(level)).net() / 1000
        each = [results.by_project[p, str(level)].net() / 1000 for p in results.projects]
        ax.bar(level, value, 0.62, color=(ORANGE if level == 5 else BLUE) if level in running
               else (OTHER if level == 5 else RAMP[2]))
        ax.scatter([level + (i - (len(each) - 1) / 2) * 0.08 for i in range(len(each))], each, s=22,
                   color=INK, edgecolor="white", linewidth=0.8, zorder=3)
        ax.text(level, -0.6, f"{value:.1f}", ha="center", va="top", fontsize=10, color=INK,
                fontweight="bold" if level == best else "normal")
    wrapped = ("nothing\n", "fix\n", "+ cause\n", "+ failed\ntries", "+ rejected\nideas", "whole\nconversation")
    ax.set_xticks(LEVELS, [f"{level}\n{name}\n\n{won[level]:.0%}" for level, name in zip(LEVELS, wrapped, strict=True)])
    ax.set_ylim(min(-2, *(results.by_project[p, str(n)].net() / 1000 - 1 for p in results.projects for n in LEVELS)), None)
    ax.text(-0.01, -0.3, "The last row: how often the level is best when the projects are drawn again", transform=ax.transAxes,
            fontsize=9.5, color=MUTED)
    ax.axhline(0, color=GRAY, linewidth=1)
    clean(ax, "What is left after paying for it" if len(running) == 1 else "What is left after paying: no clear winner",
          f"Value of right answers minus overhead, thousands of tokens. Dots are the {len(results.projects)} projects", "y")


def grid(ax, results: Results) -> None:
    worths, uses = (1000, 2000, 5000, 10_000, 20_000, 50_000, 100_000), (10, 2.5, 1, 0.5, 0.1)
    for y, use in enumerate(uses):
        for x, worth in enumerate(worths):
            level = results.best(worth=worth, uses=use)
            ax.add_patch(plt.Rectangle((x - 0.48, y - 0.47), 0.96, 0.94, color=OTHER if level == 5 else RAMP[level]))
            ax.text(x, y, level, ha="center", va="center", fontsize=11,
                    color="white" if level == 4 else INK,
                    fontweight="bold" if (worth, use) == (WORTH, USES) else "normal")
            if (worth, use) == (WORTH, USES):
                ax.add_patch(plt.Rectangle((x - 0.48, y - 0.47), 0.96, 0.94, fill=False, edgecolor=INK, linewidth=2))
    ax.set_xlim(-0.55, len(worths) - 0.45)
    ax.set_ylim(len(uses) - 0.45, -0.55)
    ax.set_xticks(range(len(worths)), [f"{w // 1000}k" for w in worths])
    ax.set_yticks(range(len(uses)), [f"{u:g}" for u in uses])
    ax.set_xlabel("What one right answer is worth, in tokens", fontsize=9.5, color=MUTED)
    ax.set_ylabel("Times each saved bug is used", fontsize=9.5, color=MUTED)
    clean(ax, "Which level to pick", "The best level for your case. Boxed: the one used in the other charts", "y")
    ax.grid(False)


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    plt.rcParams["font.family"] = ["Segoe UI", "DejaVu Sans"]
    results = Results(Path(sys.argv[1]))
    best = results.best()
    figure, axes = plt.subplots(1, 3, figsize=(19, 6.9), facecolor="white", width_ratios=(1.25, 1.1, 1))
    _, running = results.pick()
    curve(axes[0], results, best, running)
    net(axes[1], results, best, running)
    grid(axes[2], results)
    figure.text(0.03, 0.945, "How much detail is worth saving about a bug?", fontsize=16, color=INK)
    figure.subplots_adjust(left=0.03, right=0.985, top=0.77, bottom=0.25, wspace=0.17)
    figure.savefig(sys.argv[2], dpi=120)


if __name__ == "__main__":
    main()
