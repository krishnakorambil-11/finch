"""Facts and what caused them, and the questions a cause graph can answer.

This decides what the right answers are, so it is kept simple rather than fast.
A fact is orphaned when it is live and had causes, but every one is
retired, deleted or itself orphaned. One surviving cause is enough.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class Fact:
    id: str
    text: str
    causes: tuple[str, ...] = ()
    retired: bool = False


class CauseGraph:
    """Facts by id. Causes must exist, and must not form a cycle."""

    def __init__(self, facts: Iterable[Fact]):
        self.facts = {fact.id: fact for fact in facts}
        self._effects: dict[str, list[str]] = {id: [] for id in self.facts}
        for fact in self.facts.values():
            for cause in fact.causes:
                if cause not in self.facts:
                    raise ValueError(f"{fact.id} has an unknown cause, {cause}")
                self._effects[cause].append(fact.id)
        for id in self.facts:
            if id in self.why(id):
                raise ValueError(f"{id} is among its own causes")

    def why(self, id: str) -> dict[str, int]:
        """Every cause behind a fact, direct or not, and how many hops away."""
        return self._reach(id, lambda i: self.facts[i].causes)

    def downstream(self, id: str) -> dict[str, int]:
        """Every fact that has this one behind it, and how many hops away."""
        return self._reach(id, lambda i: self._effects[i])

    def supported(self, without: str | None = None) -> set[str]:
        """Live facts that still have a reason, as if `without` were retired.

        A fact without causes is a root and needs no reason. Any other needs
        one cause that is itself live and supported.
        """
        found: dict[str, bool] = {}

        def check(id: str) -> bool:
            if id not in found:
                fact = self.facts[id]
                found[id] = (not fact.retired and id != without
                             and (not fact.causes or any(map(check, fact.causes))))
            return found[id]

        return {id for id in self.facts if check(id)}

    def orphans(self) -> set[str]:
        """Live facts that had causes, and have none left."""
        return {id for id, fact in self.facts.items() if not fact.retired} - self.supported()

    def loses(self, id: str) -> set[str]:
        """The facts that would become orphans if this one were retired."""
        return self.supported() - self.supported(without=id) - {id}

    def _reach(self, start: str, step) -> dict[str, int]:
        distance: dict[str, int] = {}
        edge, hops = [start], 0
        while edge:
            hops += 1
            following = []
            for id in edge:
                for other in step(id):
                    if other not in distance:
                        distance[other] = hops
                        following.append(other)
            edge = following
        return distance
