"""Draw whether agents should share a memory, one image for each graph.

    python research/causal/chart_team.py research/phase3/results research/phase3/charts
"""

from __future__ import annotations

import sys
from pathlib import Path

import matplotlib.pyplot as plt

from charts import BLUE, GRAY, INK, MUTED, ORANGE, clean, draw
from report_team import REAL, WORTH, Results, interval, is_new, met_by_other, net, solved, work
from run import read_results

NAMES = {"none": "no memory", "own": "own", "pair": "pair", "team": "team", "everything": "everything",
         "perfect": "perfect search"}
FILL = {"none": "#e6e6e6", "own": "#c9def7", "pair": "#94bff0", "team": BLUE, "everything": "#f9b999"}


def curve(ax, results: Results) -> None:
    best, (_, running) = results.best(), results.pick()
    at = {s: (results.average(s, work) / 1000, results.average(s, solved)) for s in NAMES}
    right = max(x for x, _ in at.values()) * 1.3
    x0, y0 = at[best]
    ax.plot([0, right], [y0 + (x - x0) * 1000 / WORTH for x in (0, right)], color=MUTED, linewidth=1.2,
            linestyle=(0, (4, 3)), zorder=1)
    line = [at[s] for s in ("own", "pair", "team", "everything")]
    ax.plot(*zip(*line), color=BLUE, linewidth=1.5, alpha=0.5, zorder=2)
    placed: list[float] = []
    for s, (x, y) in sorted(at.items(), key=lambda item: item[1][1]):
        color = MUTED if s == "perfect" else GRAY if s == "none" else BLUE
        ax.errorbar(x, y, xerr=interval([v / 1000 for v in results.each(s, work)])[1],
                    yerr=interval(results.each(s, solved))[1], color=color, alpha=0.4, linewidth=1.3, zorder=3)
        ax.scatter([x], [y], s=170 if s == best else 70, color="white" if s == "perfect" else color,
                   edgecolor=MUTED if s == "perfect" else INK if s == best else "white", linewidth=2, zorder=4)
        mark = "" if s not in running else "  (sweet spot)" if len(running) == 1 else "  (could be best)"
        if s in ("none", "perfect"):
            ax.annotate(NAMES[s] + mark, (x, y), (0, 14), textcoords="offset points", ha="center", fontsize=9.5,
                        color=INK, fontweight="bold" if s == best else "normal", zorder=6,
                        bbox={"color": "white", "pad": 1})
            continue
        label = max([y, *(p + 0.055 for p in placed)])
        placed.append(label)
        ax.annotate(NAMES[s] + mark, (x, y), (max(v for v, _ in at.values()) * 1.12, label), va="center",
                    fontsize=9.5, color=INK, fontweight="bold" if s == best else "normal", zorder=6,
                    bbox={"color": "white", "pad": 1.5},
                    arrowprops={"arrowstyle": "-", "color": "#c8c8c8", "linewidth": 0.8, "shrinkB": 6})
    ax.set_xlim(0, right * 1.08)
    ax.set_ylim(0, 1.05)
    ax.set_yticks([0, 0.5, 1], ["0%", "50%", "100%"])
    ax.set_xlabel("Work for each bug, in thousands of tokens", fontsize=9.5, color=MUTED)
    clean(ax, "Bugs solved against work", "Bars: 95% intervals. Above the dashes: a better deal than the sweet spot", "y")


def left_over(ax, results: Results) -> None:
    best, won, (_, running) = results.best(), results.certainty(), results.pick()
    lowest = 0.0
    for x, s in enumerate(REAL):
        each = [v / 1000 for v in results.each(s, net())]
        value, lowest = sum(each) / len(each), min(lowest, *each)
        ax.bar(x, value, 0.62, color=BLUE if s in running else "#94bff0")
        ax.scatter([x + (i - (len(each) - 1) / 2) * 0.045 for i in range(len(each))], each, s=18, color=INK,
                   edgecolor="white", linewidth=0.7, zorder=3)
    ax.set_xticks(range(len(REAL)), [
        f"{NAMES[s]}\n{results.average(s, net()) / 1000:+.1f}\n\n{won[s]:.0%}" for s in REAL], color=INK)
    ax.get_xticklabels()[REAL.index(best)].set_fontweight("bold")
    ax.axhline(0, color=GRAY, linewidth=1)
    clean(ax, "What is left after paying for the work" + ("" if len(running) == 1 else ": no clear winner"),
          f"Value of solved bugs minus work, thousands of tokens. Dots are the {len(results.teams)} teams", "y")
    ax.text(0, -0.27, "Last row: how often the setup is best when the teams are drawn again",
            transform=ax.transAxes, fontsize=9.5, color=MUTED)


def learning(ax, results: Results) -> None:
    for s, color, shift in (("none", GRAY, -0.05), ("own", ORANGE, 0), ("team", BLUE, 0.05)):
        points = [interval([v / 1000 for v in results.each(
            s, work, lambda r, n=n: r["kind"] == "common" and r["met_before"] == n)]) for n in range(5)]
        ax.errorbar([n + shift for n in range(5)], [m for m, _ in points], yerr=[h for _, h in points], color=color,
                    linewidth=2, marker="o", markersize=7, markeredgecolor="white", elinewidth=1.2, label={
                        "none": "No memory", "own": "Own memory", "team": "Shared by the team"}[s])
    ax.set_xticks(range(5), ["first", "second", "third", "fourth", "fifth"])
    ax.set_xlabel("Which of the five agents to meet the bug", fontsize=9.5, color=MUTED)
    ax.set_ylim(0, None)
    ax.legend(frameon=False, fontsize=9.5, ncols=3, loc="upper center", bbox_to_anchor=(0.5, -0.14), labelcolor=MUTED)
    clean(ax, "Does the fifth agent have it easier?",
          "Work on a bug all five agents meet, thousands of tokens. Bars: 95% intervals", "y")


def harm(ax, results: Results) -> None:
    kinds = (("A teammate met it before", met_by_other),
             ("The same agent met it before", lambda r: r["kind"] == "own" and r["met_before"] > 0),
             ("Only looks like an earlier one", lambda r: r["kind"] == "lookalike"),
             ("Nobody met it before", lambda r: is_new(r) and r["kind"] != "lookalike"))
    for y, (_, which) in enumerate(kinds):
        middle, half = (v / 1000 for v in results.difference("team", "own", work, which))
        ax.barh(y, middle, 0.55, color=BLUE if middle < 0 else ORANGE)
        ax.errorbar(middle, y, xerr=half, color=INK, linewidth=1.3, capsize=3)
        ax.text(1.02, y, f"{middle:+.1f}", transform=ax.get_yaxis_transform(), va="center", fontsize=10, color=INK)
    ax.set_yticks(range(len(kinds)), [name for name, _ in kinds])
    ax.invert_yaxis()
    ax.axvline(0, color=GRAY, linewidth=1)
    ax.set_xlabel("Left: sharing takes less work. Right: it takes more", fontsize=9.5, color=MUTED)
    clean(ax, "Where sharing helps, and where it hurts",
          "Work with a shared memory minus own memory, thousands of tokens a bug. Lines: 95% intervals", "x")


def grid(ax, results: Results, rows: tuple, row_label: str, of, title: str, note: str) -> None:
    shares = (0, 0.1, 0.25, 0.4, 0.6, 0.8, 1)
    for y, row in enumerate(rows):
        for x, share in enumerate(shares):
            s = of(share, row)
            ax.add_patch(plt.Rectangle((x - 0.48, y - 0.47), 0.96, 0.94, color=FILL[s]))
            ax.text(x, y, NAMES[s].replace(" ", "\n"), ha="center", va="center", fontsize=9.5,
                    color="white" if s == "team" else INK)
    ax.set_xlim(-0.55, len(shares) - 0.45)
    ax.set_ylim(-0.55, len(rows) - 0.45)
    ax.set_xticks(range(len(shares)), [f"{s:.0%}" for s in shares])
    ax.set_yticks(range(len(rows)), [f"{r // 1000}k" if r else "as here" for r in rows])
    ax.set_xlabel("Share of bugs that a teammate has met before (40% in this test)", fontsize=9.5, color=MUTED)
    ax.set_ylabel(row_label, fontsize=9.5, color=MUTED)
    clean(ax, title, note, "y")
    ax.grid(False)


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    results, folder = Results(read_results(Path(sys.argv[1]))), Path(sys.argv[2])
    draw("1-solved-and-work", lambda ax: curve(ax, results), (9, 6), folder)
    draw("2-sweet-spot", lambda ax: left_over(ax, results), folder=folder)
    draw("3-first-to-fifth", lambda ax: learning(ax, results), folder=folder)
    draw("4-help-and-harm", lambda ax: harm(ax, results), (8, 4), folder)
    draw("5-if-tries-cost-more", lambda ax: grid(
        ax, results, (0, 2000, 5000, 10_000, 20_000, 50_000), "Extra tokens for each try",
        lambda share, row: results.best_for(share, extra=row), "Best memory, if a try costs more",
        f"The setup with the most value left, at {WORTH:,} tokens for a solved bug"), folder=folder)
    draw("6-if-solving-is-worth-more", lambda ax: grid(
        ax, results, (5000, 10_000, 20_000, 50_000, 100_000, 200_000), "Tokens a solved bug is worth",
        lambda share, row: results.best_for(share, worth=row), "Best memory, if a solved bug is worth more",
        "The setup with the most value left, with tries as cheap as in this test"), folder=folder)


if __name__ == "__main__":
    main()
