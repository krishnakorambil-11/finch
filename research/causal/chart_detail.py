"""Draw how much detail is worth saving.

    python research/causal/chart_detail.py research/phase1/results/detail research/phase1/charts
"""

from __future__ import annotations

import sys
from pathlib import Path

from bug_memory import LEVELS
from charts import BLUE, INK, MUTED, clean, draw
from report_detail import Results

NAMES = ("nothing\n", "error\n+ fix", "+ cause\n", "+ failed\ntries", "+ rejected\nideas", "whole\nconversation")


def performance(ax, results: Results) -> None:
    points = [results.point(str(level)) for level in LEVELS]
    scores = [p.score for p in points]
    halves = [results.interval(str(level), lambda p: p.score)[1] for level in LEVELS]
    ax.plot(LEVELS, scores, color=BLUE, linewidth=2)
    # A score can't be below 0% or above 100%, so neither can its bar.
    ax.errorbar(LEVELS, scores, yerr=[[min(h, s) for h, s in zip(halves, scores)],
                                      [min(h, 1 - s) for h, s in zip(halves, scores)]],
                color=BLUE, linewidth=0, elinewidth=1.2, marker="o", markersize=7, markeredgecolor="white")
    for level, score in zip(LEVELS, scores):
        ax.annotate(f"{score:.0%}", (level, score), (-7, 8), textcoords="offset points", ha="right", fontsize=10.5,
                    color=INK, bbox={"color": "white", "pad": 0.8})
    ax.set_xticks(LEVELS, [f"{level}\n{name}\n\n{round(p.overhead(), -2):,.0f}"
                           for level, name, p in zip(LEVELS, NAMES, points, strict=True)])
    ax.set_xlim(-0.5, 5.4)
    ax.set_ylim(0, 1.12)
    ax.set_yticks([0, 0.25, 0.5, 0.75, 1], ["0%", "25%", "50%", "75%", "100%"])
    ax.text(0, -0.3, "Last row: extra tokens for each task", transform=ax.transAxes, fontsize=9.5, color=MUTED)
    clean(ax, "More detail gives more right answers, up to level 4",
          "Right answers by how much is saved about a bug. Bars: margin of error", "y")


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    results = Results(Path(sys.argv[1]))
    draw("performance-by-level", lambda ax: performance(ax, results), Path(sys.argv[2]), (8.5, 5.5))


if __name__ == "__main__":
    main()
