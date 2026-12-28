"""Score the test of how much detail is worth saving, and find the sweet spot.

    python research/causal/report_detail.py research/data/detail

Overhead is in tokens as they are priced: a token Claude writes counts as 5,
one it reads as 1, and one it is sent again in the same session as 0.1. For
each task, it is what the task took beyond doing it with no memory, plus this
task's share of saving the bug.
"""

from __future__ import annotations

import json
import random
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from statistics import mean, stdev

from bug_memory import LEVELS, NAMES
from bugs import DEALT
from memory import words
from run import read_results
from stories import KINDS, conversation, projects

WORTH = 20_000  # What one more right answer is worth, in tokens.
USES = 2.5  # How often a saved bug is used, as in the test: 10 tasks for 4 bugs.
WRITTEN, AGAIN = 5, 0.1
T95 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262, 10: 2.228,
       11: 2.201}
RESAMPLES = 10_000


def tokens(row: dict) -> float:
    *before, last = row["sizes"]
    return last + AGAIN * sum(before) + WRITTEN * row["output_tokens"]


@dataclass(frozen=True)
class Point:
    """A setup's averages."""
    score: float
    using: float  # Tokens for each task, beyond no memory.
    saving: float  # Tokens for each bug.

    def overhead(self, uses: float = USES) -> float:
        return self.using + self.saving / uses

    def net(self, worth: float = WORTH, uses: float = USES) -> float:
        return worth * self.score - self.overhead(uses)


class Results:
    def __init__(self, folder: Path):
        self.rows = read_results(folder)
        self.saves = [json.loads(line) for line in
                      (folder / "saving.jsonl").read_text(encoding="utf-8").splitlines()]
        self.projects = sorted({r["project"] for r in self.rows})
        self.by_project = {(p, s): self._point(p, s) for p in self.projects
                           for s in {r["setup"] for r in self.rows}}

    def _point(self, project: str, setup: str) -> Point:
        rows = [r for r in self.rows if r["project"] == project and r["setup"] == setup]
        plain = [r for r in self.rows if r["project"] == project and r["setup"] == "0"]
        # The conversation is in Claude's context anyway when it saves a bug,
        # so reading it the first time isn't part of the cost.
        saves = [tokens(r) - r["sizes"][0] for r in self.saves if (r["project"], r["setup"]) == (project, setup)]
        return Point(mean(r["chosen"] == r["answer"] for r in rows),
                     mean(map(tokens, rows)) - mean(map(tokens, plain)), mean(saves) if saves else 0)

    def point(self, setup: str, projects: list[str] | None = None) -> Point:
        some = [self.by_project[p, setup] for p in projects or self.projects]
        return Point(*(mean(getattr(p, name) for p in some) for name in ("score", "using", "saving")))

    def best(self, projects: list[str] | None = None, worth: float = WORTH, uses: float = USES) -> int:
        """The level with the highest net value: the sweet spot."""
        return max(LEVELS, key=lambda level: self.point(str(level), projects).net(worth, uses))

    def certainty(self, worth: float = WORTH, uses: float = USES) -> dict[int, float]:
        """How often each level is best when the projects are drawn again."""
        rng, wins = random.Random(11), dict.fromkeys(LEVELS, 0)
        for _ in range(RESAMPLES):
            drawn = [rng.randrange(len(self.projects)) for _ in self.projects]
            nets = {level: sum(self.by_project[self.projects[i], str(level)].net(worth, uses) for i in drawn)
                    for level in LEVELS}
            wins[max(nets, key=nets.get)] += 1
        return {level: n / RESAMPLES for level, n in wins.items()}

    def pick(self) -> tuple[int, list[int]]:
        """The plan's rule: the level to prefer, and every level still in the
        running. Only one is, if it is best in at least 90% of resamples."""
        won = self.certainty()
        if won[self.best()] >= 0.9:
            return self.best(), [self.best()]
        running = [level for level in LEVELS if won[level] >= 0.1]
        return min(running, key=lambda level: self.point(str(level)).overhead()), running

    def interval(self, setup: str, of) -> tuple[float, float]:
        """An average over projects, and half its 95% t interval."""
        each = [of(self.by_project[p, setup]) for p in self.projects]
        return mean(each), T95[len(each) - 1] * stdev(each) / len(each) ** 0.5 if len(each) > 1 else 0

    def share(self, setup: str, kind: str) -> float:
        return mean(r["chosen"] == r["answer"] for r in self.rows if (r["setup"], r["kind"]) == (setup, kind))

    def wrong(self, setup: str) -> float:
        """The share answered with a wrong choice, rather than E."""
        return mean(r["chosen"] not in (r["answer"], "E") for r in self.rows if r["setup"] == setup)

    def difference(self, a: str, b: str, of) -> tuple[float, float]:
        """Average of a minus b over projects, and half its 95% t interval."""
        each = [of(self.by_project[p, a]) - of(self.by_project[p, b]) for p in self.projects]
        if len(each) < 2:
            return mean(each), float("inf")
        return mean(each), T95[len(each) - 1] * stdev(each) / len(each) ** 0.5


def leaks(folder: Path) -> dict[int, tuple[int, int]]:
    """For each level Claude saved: in how many records most of the words of
    a failed try, or of the reason an idea was turned down, can be found
    although the level has no field for it. Rough, as Claude rewords things."""
    by_name = {p.name: p for practice in (False, True) for p in projects(practice)}
    found = {}
    for level in (1, 2, 3):
        tries = reasons = 0
        for path in (folder / "saved").glob(f"*-{level}-*.json"):
            name, _, n = path.stem.rsplit("-", 2)
            bug, text = by_name[name].bugs[int(n)], words(path.read_text(encoding="utf-8"))

            def has(detail: str) -> bool:
                own = words(detail) - words(f"{bug.part} {bug.again} {bug.fix} {bug.cause}")
                return bool(own) and len(own & text) > len(own) / 2

            tries += level < 3 and sum(map(has, bug.attempts)) >= 2
            reasons += has(bug.reason)
        found[level] = tries, reasons
    return found


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    results = Results(Path(sys.argv[1]))
    setups = [*map(str, LEVELS), "perfect"]
    count = defaultdict(int)
    for r in results.rows:
        count[r["setup"]] += 1
    print(f"{len(results.projects)} projects, {len(results.rows)} tasks, {len(results.saves)} saves, "
          f"${sum(r['cost_usd'] for r in results.rows + results.saves):.2f}, "
          f"{sum(r['chosen'] is None for r in results.rows)} without a readable answer")
    print(f"\n{'level':20} {'n':>3} {'score':>6} {'wrong':>6} {'using':>7} {'saving':>7} {'overhead':>8} {'net':>7}  "
          + " ".join(f"{k:>7}" for k in KINDS))
    for s in setups:
        p, name = results.point(s), NAMES[int(s)] if s != "perfect" else "perfect records"
        print(f"{s[:1]} {name:18} {count[s]:3} {p.score:6.2f} {results.wrong(s):6.2f} {p.using:7.0f} {p.saving:7.0f} "
              f"{p.overhead():8.0f} {p.net():7.0f}  " + " ".join(f"{results.share(s, k):7.2f}" for k in KINDS))

    print("\nRecords holding detail their level has no field for:", "; ".join(
        f"level {level}: failed tries in {tries}, reasons in {reasons}"
        for level, (tries, reasons) in leaks(Path(sys.argv[1])).items()))
    print("\nEach step up, with 95% intervals over projects")
    for a, b in [(str(n), str(n - 1)) for n in LEVELS[1:]] + [("perfect", "4")]:
        gain, half = results.difference(a, b, lambda p: p.score)
        more, more_half = results.difference(a, b, Point.overhead)
        print(f"{b} to {a}: score {gain:+.2f} [{gain - half:+.2f}, {gain + half:+.2f}], "
              f"overhead {more:+.0f} [{more - more_half:+.0f}, {more + more_half:+.0f}]")

    print(f"\nSweet spot: level {results.best()} ({NAMES[results.best()]}), if a right answer is worth {WORTH} "
          f"tokens and a bug is used {USES} times")
    print("How sure:", ", ".join(f"level {n} {share:.0%}" for n, share in results.certainty().items() if share))
    chosen, running = results.pick()
    print("Clear." if len(running) == 1 else
          f"Not clear: levels {running} are all in the running. The cheapest is {chosen}.")
    worths = (1000, 2000, 5000, 10_000, 20_000, 50_000, 100_000)
    print("\nSweet spot by what a right answer is worth (across) and uses of each bug (down)")
    print(f"{'':6}" + "".join(f"{w:>8}" for w in worths))
    for uses in (0.1, 0.5, 1, 2.5, 10):
        print(f"{uses:6}" + "".join(f"{results.best(worth=w, uses=uses):>8}" for w in worths))

    whole, most = results.point("5"), results.point("4")
    other = max(results.point(str(level)).net() for level in LEVELS[:-1])
    if whole.using > most.using:
        # How many times its extra tokens the whole conversation may take.
        times = (WORTH * whole.score - other - most.using) / (whole.using - most.using)
        length = mean(len(conversation(bug)) for bug in DEALT)
        print(f"\nThe whole conversation (about {length:.0f} characters here) is worth it up to {times:.1f} times "
              f"that length, about {times * length:.0f}")

    print("\nHow often a detail must matter to be worth saving")
    for level, kind in ((2, "cause"), (3, "next"), (4, "revisit")):
        more = results.point(str(level)).overhead() - results.point(str(level - 1)).overhead()
        gain = results.share(str(level), kind) - results.share(str(level - 1), kind)
        print(f"{NAMES[level]}: {more:+.0f} tokens a task, {gain:+.2f} on tasks that need it"
              + (f": 1 task in {WORTH * gain / more:.0f}" if gain > 0 and more > 0 else ""))


if __name__ == "__main__":
    main()
