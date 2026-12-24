"""Draw Phase 1's results from the saved data.

    pip install -r research/requirements.txt
    python research/causal/charts.py research/data/recording-3

Takes the folder of projects used in the recording test, which
phase1/RECORDING.md says how to make. Writes research/phase1/results/phase1.png.
"""

from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from report import size_of
from report_recording import analyse
from run import read_results
from score import score

RESULTS = Path(__file__).resolve().parents[1] / "phase1" / "results"
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
BLUE, ORANGE, GRAY = "#257de0", "#f47230", "#a3a3a3"


def clean(ax, title: str, note: str, grid: str) -> None:
    ax.set_title(title, loc="left", fontsize=12.5, fontweight="bold", color=INK, pad=26)
    ax.text(0, 1.03, note, transform=ax.transAxes, fontsize=9.5, color=MUTED)
    ax.spines[:].set_visible(False)
    ax.tick_params(length=0, colors=MUTED, labelsize=9.5)
    ax.grid(axis=grid, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def pilot_scores(ax, rows) -> None:
    for position, (setup, color) in enumerate((("none", GRAY), ("text", BLUE), ("graph", ORANGE))):
        for group, size in enumerate((30, 300)):
            value = mean(score(r["answer"], r["reply"]).f1 for r in rows
                         if r["setup"] == setup and size_of(r) == size)
            x = group + (position - 1) * 0.27
            ax.bar(x, value, 0.25, color=color, label={"none": "No causes", "text": "Text",
                                                       "graph": "Graph"}[setup] if not group else None)
            ax.text(x, value + 0.02, f"{value:.2f}", ha="center", fontsize=9.5, color=INK)
    ax.set_xticks([0, 1], ["30 facts", "300 facts"])
    ax.set_ylim(0, 1.15)
    ax.set_yticks([0, 0.5, 1])
    clean(ax, "Text answers about as well as the graph", "Score (F1), 20 questions each", "y")
    ax.legend(frameon=False, fontsize=9.5, ncols=3, loc="upper center",
              bbox_to_anchor=(0.5, -0.08), labelcolor=MUTED)


def pilot_tokens(ax, rows) -> None:
    tokens: dict[tuple, dict[str, int]] = defaultdict(dict)
    for r in rows:
        if (r["depth"] or 0) >= 2:
            tokens[size_of(r), r["kind"], r["depth"]][r["setup"]] = r["input_tokens"] + r["output_tokens"]
    # Two questions may share a label only if they are the same size and depth.
    ordered = sorted(tokens.items(), key=lambda item: item[1]["text"])
    for y, (_, both) in enumerate(ordered):
        ax.plot([both["graph"] / 1000, both["text"] / 1000], [y, y], color=GRID, linewidth=2, zorder=1)
    for setup, color in (("text", BLUE), ("graph", ORANGE)):
        ax.scatter([both[setup] / 1000 for _, both in ordered], range(len(ordered)), s=60,
                   color=color, edgecolor="white", linewidth=1.5, zorder=2, label=setup.title())
    names = {"why": "Why", "loses": "What breaks"}
    ax.set_yticks(range(len(ordered)), [f"{names[kind]}, {depth} hops, {size} facts"
                                        for (size, kind, depth), _ in ordered])
    ax.set_xlim(0, None)
    clean(ax, "The graph takes much less work", "Thousands of tokens, for each question of 2+ hops", "x")
    ax.legend(frameon=False, fontsize=9.5, ncols=2, loc="upper center",
              bbox_to_anchor=(0.4, -0.08), labelcolor=MUTED)


def causes_found(ax, recorded) -> None:
    causes = [c for (_, kind), r in recorded.items() if kind == "links" for c in r.causes]
    bars = [("All causes", causes)]
    for position, names in ((0, {"same": "Same conversation", "earlier": "Cause told earlier",
                                 "later": "Cause told later"}),
                            (1, {"outright": "\"because of X\"", "loose": "\"given X, ...\"",
                                 "reference": "\"same reason as Z\""})):
        bars += [(label, [c for c in causes if c[position] == value]) for value, label in names.items()]
    places = [0, 1.5, 2.5, 3.5, 5, 6, 7]
    for y, (_, some) in zip(places, bars, strict=True):
        found = sum(c[2] for c in some)
        ax.barh(y, found / len(some), 0.7, color=BLUE)
        ax.text(0.015, y, f"{found / len(some):.0%}", va="center", fontsize=10,
                fontweight="bold", color="white")
        ax.text(1.02, y, f"{found} of {len(some)}", va="center", fontsize=9.5, color=INK)
    ax.axvline(0.8, color=INK, linewidth=1.2, linestyle=(0, (4, 3)))
    ax.text(0.81, -0.72, "80% target", ha="left", fontsize=9.5, color=INK)
    ax.set_yticks(places, [label for label, _ in bars])
    ax.set_ylim(7.6, -1)
    ax.set_xlim(0, 1.15)
    ax.set_xticks([0, 0.5, 1], ["0%", "50%", "100%"])
    clean(ax, "Claude links two thirds of causes correctly", "Share of true causes recorded as the right link", "x")


def recorded_scores(ax, answers) -> None:
    by_project: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for row, result in answers:
        by_project[row["setup"]][row["project"]].append(result.f1)
    for x, setup in enumerate(("perfect", "links", "words")):
        each = [mean(some) for some in by_project[setup].values()]
        ax.bar(x, mean(each), 0.5, color=GRAY if setup == "perfect" else BLUE)
        ax.text(x, 0.04, f"{mean(each):.2f}", ha="center", fontsize=12, fontweight="bold", color="white"
                if setup != "perfect" else INK)
        if setup != "perfect":
            ax.scatter([x + (i - 1.5) * 0.08 for i in range(len(each))], each, s=45, color=INK,
                       edgecolor="white", linewidth=1.5, zorder=3)
    ax.set_xticks([0, 1, 2], ["Perfect records", "Claude's records,\ncauses as links",
                              "Claude's records,\ncauses in words"])
    ax.set_ylim(0, 1.15)
    ax.set_yticks([0, 0.5, 1])
    clean(ax, "Answers from Claude's own records are worse",
          "Score (F1), 40 questions each. Dots are the 4 projects", "y")


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    plt.rcParams["font.family"] = ["Segoe UI", "DejaVu Sans"]
    pilot = read_results(RESULTS / "pilot")
    recorded, answers = analyse(Path(sys.argv[1]), RESULTS / "recording")
    figure, axes = plt.subplots(2, 2, figsize=(14, 11), facecolor="white")
    pilot_scores(axes[0, 0], pilot)
    pilot_tokens(axes[0, 1], pilot)
    causes_found(axes[1, 0], recorded)
    recorded_scores(axes[1, 1], answers)
    figure.text(0.01, 0.975, "Test 1: with perfect records, does a cause graph beat text?",
                fontsize=15, color=INK)
    figure.text(0.01, 0.485, "Test 2: can Claude keep those records itself?", fontsize=15, color=INK)
    figure.subplots_adjust(left=0.115, right=0.98, top=0.885, bottom=0.06, hspace=0.62, wspace=0.42)
    figure.savefig(RESULTS / "phase1.png", dpi=130)
    print(RESULTS / "phase1.png")


if __name__ == "__main__":
    main()
