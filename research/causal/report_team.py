"""Score the test of shared memory, by the rules in research/README.md.

    python research/causal/report_team.py research/data/team

Work is in tokens as they are priced: a token Claude writes counts as 5, one
it reads as 1, and one it is sent again in the same session as 0.1.
"""

from __future__ import annotations

import random
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean, stdev

from report_detail import RESAMPLES, T95, tokens
from run import read_results
from team import SETUPS
from teams import KINDS, OPTIONS

WORTH = 20_000  # What one more solved bug is worth, in tokens.
REAL = SETUPS[:-1]  # Perfect search can't be chosen.


def interval(each: list[float]) -> tuple[float, float]:
    """The average, and half its 95% t interval."""
    if len(each) < 2:
        return mean(each), float("inf")
    return mean(each), T95[len(each) - 1] * stdev(each) / len(each) ** 0.5


def tries(row: dict) -> int:
    return len(row["tried"])


def met_by_other(row: dict) -> bool:
    return row["kind"] in ("common", "pair") and row["met_before"] > 0


class Results:
    def __init__(self, rows: list[dict]):
        self.rows = [r | {"work": tokens(r)} for r in rows]
        self.teams = sorted({r["team"] for r in rows})
        self.groups = defaultdict(list)
        for r in self.rows:
            self.groups[r["team"], r["setup"]].append(r)

    def each(self, setup: str, of, which=lambda r: True) -> list[float]:
        """The average for each team."""
        return [mean(of(r) for r in self.groups[t, setup] if which(r)) for t in self.teams]

    def average(self, setup: str, of, which=lambda r: True) -> float:
        return mean(self.each(setup, of, which))

    def difference(self, a: str, b: str, of, which=lambda r: True) -> tuple[float, float]:
        return interval([x - y for x, y in zip(self.each(a, of, which), self.each(b, of, which), strict=True)])

    def fifth_minus_first(self, setup: str, of) -> tuple[float, float]:
        def at(n):
            return self.each(setup, of, lambda r: r["kind"] == "common" and r["met_before"] == n)
        return interval([x - y for x, y in zip(at(4), at(0), strict=True)])

    def best(self, worth: float = WORTH) -> str:
        return max(REAL, key=lambda s: self.average(s, net(worth)))

    def best_for(self, repeats: float, worth: float = WORTH, extra: float = 0) -> str:
        """The best setup if this share of bugs were ones a teammate has met,
        the rest new to everyone, and each try cost this many tokens more."""
        def value(r):
            return worth * r["solved"] - r["work"] - extra * len(r["tried"])
        return max(REAL, key=lambda s: repeats * self.average(s, value, met_by_other)
                   + (1 - repeats) * self.average(s, value, is_new))

    def certainty(self, worth: float = WORTH) -> dict[str, float]:
        """How often each setup is best when the teams are drawn again."""
        nets = {s: self.each(s, net(worth)) for s in REAL}
        rng, wins = random.Random(11), dict.fromkeys(REAL, 0)
        for _ in range(RESAMPLES):
            drawn = [rng.randrange(len(self.teams)) for _ in self.teams]
            wins[max(REAL, key=lambda s: sum(nets[s][i] for i in drawn))] += 1
        return {s: n / RESAMPLES for s, n in wins.items()}

    def pick(self) -> tuple[str, list[str]]:
        """The setup to prefer, and every one still in the running."""
        won = self.certainty()
        if won[self.best()] >= 0.9:
            return self.best(), [self.best()]
        running = [s for s in REAL if won[s] >= 0.1]
        return min(running, key=lambda s: self.average(s, work)), running

    def first_try(self, setup: str) -> float:
        return self.average(setup, lambda r: r["tried"][:1] == [r["answer"]])


def work(row: dict) -> float:
    return row["work"]


def is_new(row: dict) -> bool:
    """Nobody met its cause before. Lookalikes are among these."""
    return row["met_before"] == 0


def solved(row: dict) -> float:
    return float(row["solved"])


def net(worth: float = WORTH):
    return lambda r: worth * r["solved"] - r["work"]


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    rows = read_results(Path(sys.argv[1]))
    results = Results(rows)
    print(f"{len(results.teams)} teams, {len(rows)} sessions, ${sum(r['cost_usd'] for r in rows):.2f}, "
          f"{sum(r['out_of_turns'] for r in rows)} out of turns")
    print(f"\n{'setup':11} {'solved':>6} {'tries':>6} {'first':>6} {'work':>7} {'net':>7} {'saves':>6} {'search':>6}   "
          "solved / work by kind of bug")
    print(" " * 63 + " ".join(f"{k:>13}" for k in KINDS))
    for s in SETUPS:
        kinds = []
        for k in KINDS:
            def is_kind(r, k=k):
                return r["kind"] == k
            kinds.append(f"{results.average(s, solved, is_kind):6.2f}/{results.average(s, work, is_kind):6.0f}")

        def calls(*names):
            return results.average(s, lambda r: sum(c in names for c in r["tool_calls"]))
        print(f"{s:11} {results.average(s, solved):6.2f} {results.average(s, tries):6.2f} "
              f"{results.first_try(s):6.2f} {results.average(s, work):7.0f} {results.average(s, net()):7.0f} "
              f"{calls('save_debug', 'update_debug'):6.2f} {calls('search_debug'):6.2f}   " + " ".join(kinds))

    print("\nCommon bugs, by how many agents met them before: solved / tries / work")
    for s in SETUPS:
        print(f"{s:11} " + "  ".join(
            f"{results.average(s, solved, w):.2f}/{results.average(s, tries, w):.1f}/"
            f"{results.average(s, work, w):6.0f}"
            for w in (lambda r, n=n: r["kind"] == "common" and r["met_before"] == n for n in range(5))))

    def show(what: str, pair: tuple[float, float], digits: int = 0) -> None:
        middle, half = pair
        print(f"{what}: {middle:+.{digits}f} [{middle - half:+.{digits}f}, {middle + half:+.{digits}f}]")

    print("\nThe hypothesis, with 95% intervals over teams")
    show("Work on bugs a teammate met, Team minus Own", results.difference("team", "own", work, met_by_other))
    fewer, less = (results.difference("own", "team", of, met_by_other)[0] for of in (tries, work))
    show("Tries on those bugs, Team minus Own", results.difference("team", "own", tries, met_by_other), 2)
    print("  A try costs little here. " + (
        "Sharing takes less work already." if less >= 0 else "Sharing doesn't save tries." if fewer <= 0 else
        f"Sharing would take less work if each try cost {-less / fewer:.0f} tokens more."))
    show("Solved overall, Team minus Own", results.difference("team", "own", solved), 2)
    for s in ("none", "own", "team"):
        show(f"Work on a common bug, fifth agent minus first, {s}", results.fifth_minus_first(s, work))
    print("\nIs the test sound?")
    show("Repeats solved, perfect minus None",
         results.difference("perfect", "none", solved, lambda r: r["met_before"] > 0), 2)
    print(f"First try right with no memory: {results.first_try('none'):.2f} (at most 0.25; luck {1 / OPTIONS:.2f})")
    print("\nDoes search hold sharing back?")
    show("Net value, perfect minus Team", results.difference("perfect", "team", net()))

    chosen, running = results.pick()
    print(f"\nSweet spot at {WORTH} tokens for a solved bug: {results.best()}. "
          + ("Clear." if len(running) == 1 else f"Not clear: {', '.join(running)} are in the running; "
             f"the least work is {chosen}."))
    print("Best in this share of resamples:", ", ".join(f"{s} {v:.0%}" for s, v in results.certainty().items() if v))
    print("Best by what a solved bug is worth:",
          ", ".join(f"{w}: {results.best(w)}" for w in (2000, 5000, 10_000, 20_000, 50_000, 100_000)))
    print("\nNot in the plan, added after seeing the results")
    show("Net value, Team minus Own", results.difference("team", "own", net()))
    show("Net value, Everything minus Team", results.difference("everything", "team", net()))
    show("Solved on bugs a teammate met, Team minus Own", results.difference("team", "own", solved, met_by_other), 2)
    more = results.average("team", work) - results.average("none", work)
    right = results.average("team", solved) - results.average("none", solved)
    fewer = results.average("none", tries) - results.average("team", tries)
    if right > 0 and fewer > 0:
        print(f"Team equals None if a solved bug is worth {more / right:.0f} tokens, "
              f"or if each try costs {(more - WORTH * right) / fewer:.0f} more")


if __name__ == "__main__":
    main()
