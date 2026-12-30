"""Draw what each added agent brings, one image for each graph.

    python research/causal/chart_hosting.py research/phase3/hosting research/phase3/hosting/charts
"""

from __future__ import annotations

import sys
from math import isfinite
from pathlib import Path

from charts import BLUE, GRAY, INK, MUTED, ORANGE, clean, draw
from crew import SIZES
from report_hosting import HOSTING, Results, cost
from report_team import interval
from run import read_results

SHOWN = 50  # Bugs a month for each agent.


def bottom(ax) -> None:
    ax.set_xticks(range(1, 11))
    ax.set_xlim(0.6, 10.4)
    ax.set_xlabel("Agents sharing their notes (1 is an agent alone with its own finch)", fontsize=9.5, color=MUTED)


def performance(ax, results: Results) -> None:
    points = [(0.0, 0.0)] + [interval(results.better(s)) for s in SIZES[1:]]
    ax.errorbar(SIZES, [m for m, _ in points], yerr=[h if isfinite(h) else 0 for _, h in points], color=BLUE,
                linewidth=2, marker="o", markersize=7, markeredgecolor="white", elinewidth=1.2)
    for s, (middle, _) in zip(SIZES[1:], points[1:]):
        ax.annotate(f"{middle:.0%}", (s, middle), (-6, 9), textcoords="offset points", ha="right", fontsize=10,
                    color=INK, bbox={"color": "white", "pad": 0.8})
    ax.axhline(0, color=GRAY, linewidth=1)
    bottom(ax)
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    clean(ax, "How much better each agent gets as more share their notes",
          "Fewer tries to fix a bug than an agent alone. Where the line goes flat, more agents stop helping", "y")


def money(ax, results: Results) -> None:
    agents = range(1, 11)
    ax.plot(agents, [results.month(n, SHOWN) for n in agents], color=BLUE, linewidth=2, label="Saved on tokens")
    halves = [0] + [n * SHOWN * results.saved(n, cost("opus"))[1] for n in SIZES[1:]]
    ax.errorbar(SIZES, [results.month(n, SHOWN) for n in SIZES], yerr=[h if isfinite(h) else 0 for h in halves],
                color=BLUE, linewidth=0, marker="o", markersize=7, markeredgecolor="white", elinewidth=1.2, zorder=3)
    for name, price in HOSTING[:2]:
        ax.axhline(price, color=ORANGE, linewidth=1.3, linestyle=(0, (4, 3)))
        ax.annotate(f"{name}, ${price}", (10.4, price), (0, 4), textcoords="offset points", ha="right", fontsize=9.5,
                    color=INK, bbox={"color": "white", "pad": 0.8})
    ax.axhline(0, color=GRAY, linewidth=1)
    bottom(ax)
    ax.yaxis.set_major_formatter(lambda v, _: f"${v:,.0f}" if v >= 0 else f"-${-v:,.0f}")
    clean(ax, "Money saved in a month, against the hosting bill (estimate)",
          f"Blue: Haiku's tokens at Opus prices, with {SHOWN} bugs a month for each agent. Dashed: hosting", "y")


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    results, folder = Results(read_results(Path(sys.argv[1]))), Path(sys.argv[2])
    draw("1-performance", lambda ax: performance(ax, results), folder=folder)
    draw("2-money", lambda ax: money(ax, results), folder=folder)


if __name__ == "__main__":
    main()
