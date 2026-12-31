"""Score the test of team size, by the rules in research/README.md.

    python research/causal/report_hosting.py research/data/hosting

Every size is compared with an agent alone with its own finch, on the same
bugs. Intervals are 95% t intervals over the crews.
"""

from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean

from crew import SIZES
from report_team import interval
from run import read_results

# Dollars for a million tokens: new ones, which are also written to the cache,
# those sent again from it, and those Claude writes. Checked 2026-12-30.
PRICES = {"haiku": (0.125, 0.01, 0.50), "opus": (5, 0.20, 20)}
HOSTING = (("one small server", 6), ("cheap Kubernetes", 12), ("Kubernetes on Amazon", 73))  # Dollars a month.
BUGS = (10, 25, 50, 100)  # That each agent meets in a month.
READING = ("search_debug", "read_debug", "read_debug_versions", "search_commits", "engine_stats", "explain_read")
LEVEL = 0.9


def sizes(row: dict) -> list[int]:
    return [s["size"] for s in row["steps"]]


def tokens(row: dict) -> float:
    """As priced in Haiku: a token written counts as 5, one sent again as 0.1."""
    *before, last = sizes(row)
    return last + 0.1 * sum(before) + 5 * row["output_tokens"]


def reading(row: dict) -> float:
    """The part of `tokens` that came from searching and reading notes: what
    Claude was told, and sent again with every later request. What it wrote to
    ask isn't in it."""
    total, all_sizes = 0.0, sizes(row)
    for n, step in enumerate(row["steps"][:-1]):
        chars = sum(asked + told for _, asked, told in step["calls"])
        notes = sum(told for name, _, told in step["calls"] if name in READING)
        if notes:
            grew = max(0, all_sizes[n + 1] - all_sizes[n]) * notes / chars
            total += grew * (1 + 0.1 * (len(all_sizes) - n - 2))
    return total


def cost(model: str):
    """Dollars. For Opus, as if it had used the same tokens as Haiku."""
    new, again, written = PRICES[model]

    def of(row: dict) -> float:
        *before, last = sizes(row)
        return (last * new + sum(before) * again + row["output_tokens"] * written) / 1e6
    return of


def tries(row: dict) -> int:
    return row["tries"]


def solved(row: dict) -> bool:
    return row["solved"]


def first_try(row: dict) -> bool:
    return row["solved"] and row["tries"] == 1


def met_teammate(row: dict) -> bool:
    return row["met_teammate"] and not row["met_self"]


def new_to_all(row: dict) -> bool:
    return not row["met_self"] and not row["met_anyone"]


class Results:
    def __init__(self, rows: list[dict]):
        self.rows, self.crews = rows, sorted({r["crew"] for r in rows})
        self.at: dict = defaultdict(dict)
        for r in rows:
            self.at[r["crew"], r["size"]][r["turn"]] = r

    def each(self, size: int, of, which=lambda r: True) -> list[float]:
        """The average for each crew that has such bugs."""
        found = [[of(r) for r in self.at[c, size].values() if which(r)] for c in self.crews]
        return [mean(f) for f in found if f]

    def average(self, size: int, of, which=lambda r: True) -> float:
        each = self.each(size, of, which)
        return mean(each) if each else float("nan")

    def saved(self, size: int, of, which=lambda r: True, than: int = 1) -> tuple[float, float]:
        """How much less than an agent alone, on the same bugs, and half the
        interval. `which` looks at the bug as the bigger team met it."""
        each = []
        for c in self.crews:
            pairs = [of(self.at[c, than][n]) - of(r) for n, r in self.at[c, size].items() if which(r)]
            each += [mean(pairs)] if pairs else []
        return interval(each) if each else (float("nan"), float("inf"))

    def better(self, size: int) -> list[float]:
        """The share of an agent's tries that sharing saves, for each crew."""
        return [1 - shared / alone for shared, alone in zip(self.each(size, tries), self.each(1, tries), strict=True)]

    def levels_off(self) -> int | None:
        """The smallest size with at least 90% of the largest saving in tries."""
        saving = {s: self.saved(s, tries)[0] for s in SIZES[1:]}
        most = max(saving.values())
        return next(s for s in SIZES[1:] if saving[s] >= LEVEL * most) if most > 0 else None

    def month(self, agents: int, bugs: int, model: str = "opus") -> float:
        """Dollars that a team saves in a month. Between two sizes that were
        tested, on the line between them."""
        def at(size):
            return self.saved(size, cost(model))[0] if size > 1 else 0.0
        above = next(s for s in SIZES if s >= agents)
        below = max(s for s in SIZES if s <= agents)
        part = (agents - below) / (above - below) if above > below else 0
        return agents * bugs * (at(below) + part * (at(above) - at(below)))

    def pays_from(self, price: float, bugs: int, model: str = "opus") -> int | None:
        return next((n for n in range(2, SIZES[-1] + 1) if self.month(n, bugs, model) >= price), None)


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    rows = read_results(Path(sys.argv[1]))
    results = Results(rows)
    print(f"{len(results.crews)} crews, {len(rows)} sessions, ${sum(r['cost_usd'] for r in rows):.2f}, "
          f"{sum(r['out_of_turns'] for r in rows)} out of turns, {sum(not r['solved'] for r in rows)} not solved")
    counted = sum(map(cost("haiku"), rows))
    print(f"Cost by our count of tokens: ${counted:.2f}")

    print(f"\n{'agents':>6} {'solved':>7} {'tries':>6} {'first':>6} {'tokens':>7} {'reading':>8} "
          f"{'haiku $':>8} {'opus $':>7} {'met':>5}")
    for s in (0, *SIZES):
        print(f"{s or 'none':>6} {results.average(s, solved):7.2f} {results.average(s, tries):6.2f} "
              f"{results.average(s, first_try):6.2f} {results.average(s, tokens):7.0f} "
              f"{results.average(s, reading):8.0f} {results.average(s, cost('haiku')):8.5f} "
              f"{results.average(s, cost('opus')):7.4f} {results.average(s, lambda r: r['met_teammate']):5.2f}")

    def show(pair: tuple[float, float], digits: int) -> str:
        middle, half = pair
        return f"{middle:+.{digits}f} [{middle - half:+.{digits}f}, {middle + half:+.{digits}f}]"

    for name, which in (("all bugs", lambda r: True), ("only a teammate met it", met_teammate),
                        ("met by the agent itself", lambda r: r["met_self"]), ("nobody met it", new_to_all)):
        print(f"\nSaved for each bug, compared with an agent alone: {name}")
        for s in SIZES[1:]:
            print(f"{s:6}  tries {show(results.saved(s, tries, which), 2)}  "
                  f"tokens {show(results.saved(s, tokens, which), 0)}  opus $ {show(results.saved(s, cost('opus'), which), 4)}")
    print("\nNo memory, compared with an agent alone: "
          f"tries {show(results.saved(0, tries), 2)}  tokens {show(results.saved(0, tokens), 0)}")
    print(f"\nTries level off at: {results.levels_off()} agents")
    for model in ("opus", "haiku"):
        print(f"\nAgents from which sharing pays for hosting, at {model} prices, by bugs a month for each agent")
        for name, price in HOSTING:
            print(f"  {name} (${price}): " + ", ".join(
                f"{b}: {results.pays_from(price, b, model) or 'never up to 10'}" for b in BUGS))


if __name__ == "__main__":
    main()
