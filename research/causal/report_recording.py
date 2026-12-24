"""Score what record.py saved: the recorded causes, and the answers.

    python research/causal/report_recording.py research/data/recording research/data/recorded

Recorded facts are matched to the true ones by the words they share. Matches
that could be wrong are listed, to check by hand.
"""

from __future__ import annotations

import json
import math
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from statistics import mean
from typing import Any

from conversations import CONVERSATIONS, Conversations, load
from graph import CauseGraph, Fact
from memory import words
from notebook import Store, load_store
from record import SETUPS, store_path
from run import read_results
from score import Score, clean_id, read_answer, score

# Below this share of a true fact's words (rare ones count more), no match.
MIN_OVERLAP = 0.6
CLOSE = 0.15


@dataclass
class Match:
    true_id: dict[str, str]  # Recorded id, to true id. Invented facts aren't in it.
    doubtful: list[str]


def match(store: Store, facts: list[Fact]) -> Match:
    index = {f.id: words(f.text) for f in facts}
    count = Counter(word for some in index.values() for word in some)
    weight = {word: math.log(1 + len(facts) / n) for word, n in count.items()}
    total = {id: sum(weight[w] for w in some) for id, some in index.items()}
    result = Match({}, [])
    for id, recorded in store.items():
        got = words(recorded["text"])
        ranked = sorted(((sum(weight[w] for w in index[t] & got) / total[t], t) for t in index),
                        reverse=True)
        (best, true), (second, _) = ranked[:2]
        if best >= MIN_OVERLAP:
            result.true_id[id] = true
        if abs(best - MIN_OVERLAP) < CLOSE or (best >= MIN_OVERLAP and best - second < CLOSE):
            result.doubtful.append(f"{recorded['text']!r} ({best:.2f}, next {second:.2f})")
    return result


@dataclass
class Recorded:
    """How well one memory matches its project."""
    facts_found: int = 0
    facts_true: int = 0
    facts_twice: int = 0
    invented: list[str] = field(default_factory=list)
    retired_found: int = 0
    retired_true: int = 0
    retired_wrongly: int = 0
    # Links only.
    causes: list[tuple[str, str, bool]] = field(default_factory=list)  # When, how, found.
    recorded_causes: int = 0
    wrong: list[str] = field(default_factory=list)
    trapped: int = 0
    doubtful: list[str] = field(default_factory=list)


def compare(store: Store, facts: list[Fact], told: Conversations, links: bool) -> Recorded:
    found = match(store, facts)
    by_id = {f.id: f for f in facts}
    graph = CauseGraph(facts)
    got = Counter(found.true_id.values())
    retired = {found.true_id[i] for i, f in store.items() if f["retired"] and i in found.true_id}
    result = Recorded(
        facts_found=len(got), facts_true=len(facts), facts_twice=sum(got.values()) - len(got),
        invented=[f["text"] for i, f in store.items() if i not in found.true_id],
        retired_found=sum(f.retired and f.id in retired for f in facts),
        retired_true=sum(f.retired for f in facts),
        retired_wrongly=sum(not by_id[i].retired for i in retired), doubtful=found.doubtful)
    if not links:
        return result

    edges = {(found.true_id.get(effect, f"?{effect}"), found.true_id.get(cause, f"?{cause}"))
             for effect, fact in store.items() for cause in fact["causes"]}
    true = {(t.effect, t.cause) for t in told.causes}
    result.causes = [(t.when, t.how, (t.effect, t.cause) in edges) for t in told.causes]
    result.recorded_causes = len(edges)
    result.trapped = len(edges & set(told.traps))

    references = {(t.effect, t.same_as) for t in told.causes if t.same_as}

    def text(id: str) -> str:
        return by_id[id].text if id in by_id else f"[invented] {store[id[1:]]['text']}"

    for effect, cause in sorted(edges - true):
        # A copy: a known fact saved again under the name people use for it, or
        # as "X is because of Y", with the link on the copy.
        note = ("trap" if (effect, cause) in told.traps else
                "same reason as" if (effect, cause) in references else
                "copy" if effect == cause or not {effect, cause} <= by_id.keys() else
                "indirect" if effect in by_id and cause in graph.why(effect) else
                "backwards" if (cause, effect) in true else "unrelated")
        result.wrong.append(f"{note}: {text(effect)} <- {text(cause)}")
    return result


def score_row(row: dict[str, Any], store: Store, facts: list[Fact]) -> Score:
    """As in the pilot, once the memory's ids are turned into the true ones."""
    if row["setup"] == "perfect" or isinstance(row["answer"], bool):
        return score(row["answer"], row["reply"])
    given = read_answer(row["reply"], "ids")
    if not isinstance(given, list):
        return score(row["answer"], "")
    true_id = match(store, facts).true_id
    ids = sorted({true_id.get(clean_id(i), f"?{clean_id(i)}") for i in given})
    return score(row["answer"], json.dumps({"ids": ids}))


def share(found: int, total: int) -> str:
    return f"{found}/{total} ({found / total:.0%})" if total else "-"


def analyse(projects: Path, out: Path) -> tuple[dict, list[tuple[dict[str, Any], Score]]]:
    """Every memory compared with its project, and every answer scored."""
    recorded, truth, stores = {}, {}, {}
    for path in sorted(projects.glob("*.json")):
        facts, told = load(path)
        truth[path.stem] = facts
        for kind in ("links", "words"):
            file = store_path(out, path.stem, kind, CONVERSATIONS)
            if file.exists():
                stores[path.stem, kind] = load_store(file)
                recorded[path.stem, kind] = compare(
                    stores[path.stem, kind], facts, told, kind == "links")
    answers = [(r, score_row(r, stores.get((r["project"], r["setup"]), {}), truth[r["project"]]))
               for r in read_results(out)]
    return recorded, answers


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    projects, out = map(Path, sys.argv[1:])
    recorded, answers = analyse(projects, out)

    print("== Facts recorded")
    for kind in ("links", "words"):
        some = [r for (_, k), r in recorded.items() if k == kind]
        if some:
            print(f"{kind}: found {share(sum(r.facts_found for r in some), sum(r.facts_true for r in some))}, "
                  f"saved twice {sum(r.facts_twice for r in some)}, "
                  f"invented {sum(len(r.invented) for r in some)}; retired "
                  f"{share(sum(r.retired_found for r in some), sum(r.retired_true for r in some))}, "
                  f"wrongly {sum(r.retired_wrongly for r in some)}")

    links = {p: r for (p, k), r in recorded.items() if k == "links"}
    causes = [c for r in links.values() for c in r.causes]
    if causes:
        total = sum(r.recorded_causes for r in links.values())
        right = sum(c[2] for c in causes)
        print("\n== Causes recorded as links")
        print(f"found {share(right, len(causes))}; right {share(right, total)}; "
              f"traps recorded {sum(r.trapped for r in links.values())}")
        kinds = Counter(line.split(":")[0] for r in links.values() for line in r.wrong)
        print("wrong ones: " + ", ".join(f"{n} {kind}" for kind, n in kinds.most_common()))
        for position, label in ((0, "when"), (1, "how")):
            for value in dict.fromkeys(sorted(c[position] for c in causes)):
                some = [c[2] for c in causes if c[position] == value]
                print(f"  {label} {value:10} {share(sum(some), len(some))}")
        for project, r in links.items():
            print(f"  {project}: found {share(sum(c[2] for c in r.causes), len(r.causes))}, "
                  f"right {share(sum(c[2] for c in r.causes), r.recorded_causes)}")

    if answers:
        print("\n== Answers")
        by_kind: dict[tuple, dict[str, list[Score]]] = defaultdict(lambda: defaultdict(list))
        for row, result in answers:
            for key in (("all", 0), (row["kind"], row["depth"] or 0)):
                by_kind[key][row["setup"]].append(result)
        print(f"{'F1':16}" + "".join(f"{s:>9}" for s in SETUPS))
        for (kind, depth), found in sorted(by_kind.items()):
            name = f"{kind}, depth {depth}" if depth else kind
            print(f"{name:16}" + "".join(
                f"{mean(x.f1 for x in found[s]):9.2f}" if found[s] else f"{'-':>9}" for s in SETUPS))
        print(f"{'exact':16}" + "".join(
            f"{mean(x.exact for x in by_kind['all', 0][s]):9.2f}" if by_kind["all", 0][s]
            else f"{'-':>9}" for s in SETUPS))

    print("\n== To check by hand")
    for (project, kind), r in recorded.items():
        for label, lines in (("wrong cause", r.wrong), ("invented", r.invented),
                             ("doubtful match", r.doubtful)):
            for line in lines:
                print(f"{project} {kind}, {label}: {line}")


if __name__ == "__main__":
    main()
