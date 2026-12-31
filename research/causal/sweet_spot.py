"""Work out how much overhead is worth it, from phase 1's saved results.

    python research/causal/sweet_spot.py research/data/recording-3

Takes the folder of projects used in the recording test, which
phase1/RECORDING.md says how to make.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean

from report_recording import analyse
from run import read_results
from score import score

RESULTS = Path(__file__).resolve().parents[1] / "phase1" / "results"
ENOUGH = 0.9  # The sweet spot is the smallest budget giving this share of the full score.


def tokens(row: dict) -> int:
    return row["input_tokens"] + row["output_tokens"]


def within(answers: list[tuple[int, float]], budget: float) -> float:
    """The average score if any session needing more than the budget scored 0."""
    return mean(f1 if used <= budget else 0 for used, f1 in answers)


def sweet_spot(answers: list[tuple[int, float]], enough: float = ENOUGH) -> int:
    full = within(answers, float("inf"))
    return min(used for used, _ in answers if within(answers, used) >= enough * full - 1e-9)


def budgets(rows: list[dict]) -> None:
    for setup, name in (("none", "No causes"), ("text", "Text"), ("graph", "Graph")):
        answers = sorted((tokens(r), score(r["answer"], r["reply"]).f1) for r in rows if r["setup"] == setup)
        spot = sweet_spot(answers)
        print(f"{name}: sweet spot {spot} tokens, score {within(answers, spot):.3f} of "
              f"{within(answers, float('inf')):.3f}; "
              + ", ".join(f"{e:.0%}: {sweet_spot(answers, e)}" for e in (0.8, 0.85, 0.95)))


def payback(recording: list[dict], answers) -> None:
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
    for project in sorted(record["links"]):
        extra = record["links"][project] - record["words"][project]
        saved = mean(ask["words"][project]) - mean(ask["links"][project])
        after = extra / saved if saved > 0 else float("inf")
        print(f"{project}: {extra} more to record, {saved:.0f} saved a question, even after {after:.1f}")
    print(f"recording {fixed}; each question {each}; even after {even:.1f}")


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    lines = (RESULTS / "recording" / "recording.jsonl").read_text(encoding="utf-8").splitlines()
    _, answers = analyse(Path(sys.argv[1]), RESULTS / "recording")
    budgets(read_results(RESULTS / "pilot"))
    payback([json.loads(line) for line in lines], answers)


if __name__ == "__main__":
    main()
