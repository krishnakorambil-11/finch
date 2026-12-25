"""Chart how much overhead is worth it, from phase 1's saved results.

    pip install -r research/requirements.txt
    python research/causal/sweet_spot.py research/data/recording-3

Takes the folder of projects used in the recording test, which
phase1/RECORDING.md says how to make. Writes
research/phase1/results/sweet_spot.png, and prints the numbers in it.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from charts import BLUE, GRAY, INK, MUTED, ORANGE, RESULTS, clean
from report_recording import analyse
from run import read_results
from score import score

GREEN = "#00b894"  # Links has no graph tools, so it doesn't share Graph's color.
ENOUGH = 0.9  # The sweet spot is the smallest budget giving this share of the full score.


def tokens(row: dict) -> int:
    return row["input_tokens"] + row["output_tokens"]


def within(answers: list[tuple[int, float]], budget: float) -> float:
    """The average score if any session needing more than the budget scored 0."""
    return mean(f1 if used <= budget else 0 for used, f1 in answers)


def sweet_spot(answers: list[tuple[int, float]], enough: float = ENOUGH) -> int:
    full = within(answers, float("inf"))
    return min(used for used, _ in answers if within(answers, used) >= enough * full - 1e-9)


def budgets(ax, rows: list[dict]) -> None:
    for setup, name, color, dx, dy in (("none", "No causes", GRAY, 1.12, -0.09), ("text", "Text", BLUE, 0, -0.12),
                                       ("graph", "Graph", ORANGE, 1.12, -0.1)):
        answers = sorted((tokens(r), score(r["answer"], r["reply"]).f1) for r in rows if r["setup"] == setup)
        xs = [4000, *(used for used, _ in answers if 4000 < used < 110_000), 110_000]
        ax.step(xs, [within(answers, x) for x in xs],
                where="post", color=color, linewidth=2, label=name)
        spot = sweet_spot(answers)
        at = within(answers, spot)
        ax.scatter([spot], [at], s=90, color=color, edgecolor="white", linewidth=2, zorder=5)
        ax.text(spot * (dx or 1), at + dy, f"{name}: {spot / 1000:.0f}k tokens\nscore {at:.2f}",
                ha="left" if dx else "center", va="center", fontsize=9.5, color=INK)
        print(f"{name}: sweet spot {spot} tokens, score {at:.3f} of {within(answers, float('inf')):.3f}; "
              + ", ".join(f"{e:.0%}: {sweet_spot(answers, e)}" for e in (0.8, 0.85, 0.95)))
    ax.set_xscale("log")
    ax.set_xlim(4000, 110_000)
    ax.set_xticks([5000, 10_000, 20_000, 50_000, 100_000], ["5k", "10k", "20k", "50k", "100k"])
    ax.minorticks_off()
    ax.set_ylim(0, 1.08)
    ax.set_yticks([0, 0.5, 1])
    ax.set_xlabel("Token limit for each question (each step right costs more)", fontsize=9.5, color=MUTED)
    clean(ax, "Past the dot, more tokens buy little",
          f"Average score if a question may use at most this many. Dot: {ENOUGH:.0%} of the full score", "y")


def payback(ax, recording: list[dict], answers) -> None:
    record: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    ask: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    for r in recording:
        record[r["setup"]][r["project"]] += tokens(r)
    for r, _ in answers:
        ask[r["setup"]][r["project"]].append(tokens(r))
    fixed = {s: mean(record[s].values()) for s in ("words", "links")}
    each = {s: mean(mean(v) for v in ask[s].values()) for s in ("words", "links")}
    even = (fixed["links"] - fixed["words"]) / (each["words"] - each["links"])
    # How many questions it takes in each project. A project may never pay back.
    evens = []
    for project in sorted(record["links"]):
        extra = record["links"][project] - record["words"][project]
        saved = mean(ask["words"][project]) - mean(ask["links"][project])
        evens.append(extra / saved if saved > 0 else float("inf"))
        print(f"{project}: {extra} more to record, {saved:.0f} saved a question, even after {evens[-1]:.1f}")
    shown = 20
    for setup, name, color in (("words", "Causes in words", GRAY), ("links", "Causes as links", GREEN)):
        ax.plot([0, shown], [fixed[setup] / 1000, (fixed[setup] + shown * each[setup]) / 1000],
                color=color, linewidth=2, label=name)
    y = (fixed["links"] + even * each["links"]) / 1000
    ax.scatter([even], [y], s=90, color=INK, edgecolor="white", linewidth=2, zorder=5)
    ax.annotate(f"Links pay off after about {even:.0f} questions\n({min(evens):.0f} to {max(evens):.0f} in the 4 projects)", (even, y), (even + 1.2, y - 95),
                fontsize=9.5, color=INK, arrowprops={"arrowstyle": "-", "color": MUTED})
    ax.set_xlim(0, shown)
    ax.set_ylim(0, None)
    ax.set_xticks([0, 5, 10, 15, 20])
    ax.set_xlabel("Questions asked about the project", fontsize=9.5, color=MUTED)
    clean(ax, "Recording links costs more, then pays back",
          "Thousands of tokens in total: recording 30 facts, then asking. Both scored 0.69", "y")
    print(f"recording {fixed}; each question {each}; even after {even:.1f}")


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    plt.rcParams["font.family"] = ["Segoe UI", "DejaVu Sans"]
    lines = (RESULTS / "recording" / "recording.jsonl").read_text(encoding="utf-8").splitlines()
    _, answers = analyse(Path(sys.argv[1]), RESULTS / "recording")
    figure, axes = plt.subplots(1, 2, figsize=(14, 6.6), facecolor="white")
    budgets(axes[0], read_results(RESULTS / "pilot"))
    payback(axes[1], [json.loads(line) for line in lines], answers)
    for ax in axes:
        ax.legend(frameon=False, fontsize=9.5, ncols=3, loc="upper center",
                  bbox_to_anchor=(0.5, -0.14), labelcolor=MUTED)
    figure.text(0.04, 0.955, "How much overhead is worth it?", fontsize=15, color=INK)
    figure.subplots_adjust(left=0.04, right=0.98, top=0.8, bottom=0.2, wspace=0.14)
    figure.savefig(RESULTS / "sweet_spot.png", dpi=130)


if __name__ == "__main__":
    main()
