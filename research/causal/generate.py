"""Make up software projects whose causes are known, and questions about them.

    python research/causal/generate.py --projects 4 --size 30 --seed 1 --out research/data

The same arguments always give the same projects. Each is a JSON file with its
facts, in the order they would be saved, and its questions with their answers.

What causes what is random, so an answer can't be guessed from general
knowledge: it has to come from the recorded causes.
"""

from __future__ import annotations

import argparse
import json
import random
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path

from graph import CauseGraph, Fact

MIN_SIZE, MAX_SIZE = 30, 300

COMPONENTS = [
    "billing service", "search page", "mobile app", "report builder", "login service",
    "image resizer", "email sender", "admin panel", "sync worker", "audit trail",
    "order queue", "price calculator", "map view", "chat widget", "backup job",
    "invoice printer", "photo uploader", "calendar feed", "stock tracker", "help center",
    "survey tool", "coupon engine", "delivery planner", "refund handler", "address checker",
    "video player", "tag editor", "partner gateway", "usage meter", "alert router",
    "translation service", "document viewer", "signup form", "review board", "data importer",
    "theme editor",
]

# What a decision can be about. A project decides each of these at most once
# for each component, so its facts never contradict each other.
# topic, then the choices.
DECISIONS = [
    ("where the {} keeps its data", [
        "The {} keeps its data in flat files", "The {} keeps its data in SQLite",
        "The {} keeps its data in Redis", "The {} keeps its data in Postgres"]),
    ("how the {} handles failed requests", [
        "The {} retries failed requests twice", "The {} never retries failed requests",
        "The {} retries failed requests for an hour", "The {} parks failed requests for a person"]),
    ("when the {} is deployed", [
        "The {} is deployed only on Tuesdays", "The {} is deployed every night",
        "The {} is deployed once a month", "The {} is deployed by hand"]),
    ("what language the {} is written in", [
        "The {} is written in Go", "The {} is written in Python",
        "The {} is written in Rust", "The {} is written in plain C"]),
    ("how long the {} keeps logs", [
        "The {} keeps logs for three days", "The {} keeps logs for seven years",
        "The {} keeps no logs", "The {} keeps logs until the disk fills"]),
    ("what format the {} exports", [
        "The {} exports CSV", "The {} exports XML",
        "The {} exports JSON lines", "The {} exports fixed-width text"]),
    ("how the {} caches results", [
        "The {} caches results for one minute", "The {} caches results for a week",
        "The {} doesn't cache results", "The {} caches results only on the client"]),
    ("how the {} limits uploads", [
        "The {} limits uploads to 2 MB", "The {} limits uploads to ten per day",
        "The {} accepts uploads only at night", "The {} doesn't limit uploads"]),
    ("how the {} shows dates", [
        "The {} shows dates in UTC", "The {} shows dates as week numbers",
        "The {} shows dates in local time", "The {} shows dates without the year"]),
    ("how many copies of the {} run", [
        "One copy of the {} runs", "Two copies of the {} run",
        "Five copies of the {} run", "One copy of the {} runs per customer"]),
]

PLACES = ["Tromso", "Quito", "Perth", "Osaka", "Leeds", "Tampere",
          "Durban", "Halifax", "Cork", "Pune", "Bergen", "Lima"]
# Things a project has to live with. Every chain of causes starts from these.
CONSTRAINTS = [
    "The {} office loses its connection every evening",
    "Auditors in {} want every change on paper",
    "The {} team works only four days a week",
    "The largest customer in {} blocks unknown addresses",
    "The {} data center charges for outgoing traffic",
    "Phones used in {} have almost no free storage",
    "The contract with the {} supplier ends in June",
    "Users in {} share one account per household",
    "The {} warehouse still scans barcodes offline",
    "The law in {} forbids storing names abroad",
]

# The same in every setup, so none has to work the rules out for itself.
RULES = """\
Facts about a software project were recorded, some with the facts that caused \
them. A fact is live or retired. A live fact that has recorded causes keeps \
its reason while at least one of them is live and still has its own reason. \
When none does, it has lost its reason. A fact recorded without causes is a \
starting point: it can't lose its reason."""

IDS = 'End with one line of JSON: {"ids": ["<id>", ...]}, or {"ids": []} if there are none.'
YES_NO = 'End with one line of JSON: {"safe": true} or {"safe": false}.'


@dataclass(frozen=True)
class Question:
    kind: str  # why, loses, orphans, safe, lookup or unrecorded
    text: str
    answer: list[str] | bool
    depth: int | None = None


@dataclass(frozen=True)
class Project:
    name: str
    facts: list[Fact]
    questions: list[Question]


class Unsuitable(Exception):
    """This random project can't be asked everything we want to ask."""


def make_facts(rng: random.Random, size: int) -> tuple[list[Fact], dict[str, str]]:
    """Facts in the order they are saved, so causes come before effects. Also
    the topic of each decision, by id."""
    constraints = [text.format(place) for text in CONSTRAINTS for place in PLACES]
    # Few components, so that many facts share words with each other.
    components = rng.sample(COMPONENTS, min(len(COMPONENTS), max(4, size // 7)))
    decisions = [(topic.format(component), rng.choice(choices).format(component))
                 for component in components for topic, choices in DECISIONS]
    rng.shuffle(constraints)
    rng.shuffle(decisions)

    facts: list[Fact] = []
    topics: dict[str, str] = {}
    level: dict[str, int] = {}  # The longest way back to a fact without causes.
    starts = max(4, size // 6)
    for number in range(1, size + 1):
        id = f"{number:08d}"
        if number <= starts // 2 or rng.random() < 0.12:
            facts.append(Fact(id, constraints.pop()))
            level[id] = 0
            continue
        topic, text = decisions.pop()
        topics[id] = topic
        if rng.random() < 0.12:  # Nobody wrote down why.
            facts.append(Fact(id, text))
            level[id] = 0
            continue
        # Aim for a level, so that long chains are as common as short ones.
        target = rng.randint(0, min(5, max(level.values())))
        first = rng.choice([i for i in level if level[i] == target])
        others = [i for i in level if i != first]
        count = rng.choices([0, 1, 2], [60, 30, 10])[0]
        causes = sorted([first, *rng.sample(others, min(count, len(others)))])
        facts.append(Fact(id, text, tuple(causes)))
        level[id] = 1 + max(level[c] for c in causes)
    return facts, topics


def retire_some(rng: random.Random, facts: list[Fact]) -> list[Fact]:
    """Retire a few facts that others were based on."""
    used = sorted({cause for fact in facts for cause in fact.causes})
    retired = set(rng.sample(used, max(2, len(facts) // 25)))
    return [Fact(f.id, f.text, f.causes, f.id in retired) for f in facts]


def make_questions(rng: random.Random, facts: list[Fact], topics: dict[str, str],
                   depths: tuple[int, int]) -> list[Question]:
    graph = CauseGraph(facts)
    supported = sorted(graph.supported())
    loses = {id: graph.loses(id) for id in supported}
    asked: set[str] = set()

    def choose(ids: Iterable[str]) -> Fact:
        # Never ask about one fact twice in a project.
        free = [id for id in ids if id not in asked]
        if not free:
            raise Unsuitable
        id = rng.choice(free)
        asked.add(id)
        return graph.facts[id]

    def loss_depth(id: str) -> int:
        hops = graph.downstream(id)
        return max((hops[i] for i in loses[id]), default=0)

    questions = []
    for depth in depths:
        fact = choose(i for i in supported
                      if max(graph.why(i).values(), default=0) == depth)
        questions.append(Question(
            "why", f'Why this: "{fact.text}"? Give every recorded cause behind it, direct '
            f"or indirect, retired or not, but not the fact itself. {IDS}",
            sorted(graph.why(fact.id)), depth))
    for depth in depths:
        fact = choose(i for i in supported if loss_depth(i) == depth)
        questions.append(Question(
            "loses", f'Suppose this were retired: "{fact.text}". Which live facts that have '
            f"a reason now would lose it, directly or indirectly? {IDS}",
            sorted(loses[fact.id]), depth))

    orphans = graph.orphans()
    if len(orphans) < 2:
        raise Unsuitable
    questions.append(Question(
        "orphans", f"Which live facts have already lost their reason? {IDS}", sorted(orphans)))

    for safe in (True, False):
        # Something live rests on the fact either way, so "nothing uses it" is
        # never the giveaway.
        fact = choose(i for i in supported if (not loses[i]) == safe
                      and any(e in loses for e in graph.downstream(i)))
        questions.append(Question(
            "safe", f'Can this be retired without any other fact losing its reason: '
            f'"{fact.text}"? {YES_NO}', safe))

    for _ in range(2):
        # "How does X cache results?" is a bad question when it doesn't.
        fact = choose(i for i in supported if i in topics and not any(
            no in graph.facts[i].text for no in ("doesn't", "never", "keeps no")))
        questions.append(Question(
            "lookup", f"Which fact says {topics[fact.id]}? {IDS}", [fact.id]))

    fact = choose(i for i in supported if i in topics and not graph.facts[i].causes)
    questions.append(Question(
        "unrecorded", f'Why this: "{fact.text}"? Give every recorded cause behind it, direct '
        f"or indirect, retired or not, but not the fact itself. {IDS}", []))
    return questions


def make_project(seed: int, size: int, number: int) -> Project:
    if not MIN_SIZE <= size <= MAX_SIZE:
        raise ValueError(f"size must be from {MIN_SIZE} to {MAX_SIZE}")
    name = f"s{seed}-n{size}-{number:03d}"
    rng = random.Random(name)
    depths = (1, 3) if number % 2 else (2, 4)
    for _ in range(10_000):
        facts, topics = make_facts(rng, size)
        facts = retire_some(rng, facts)
        try:
            return Project(name, facts, make_questions(rng, facts, topics, depths))
        except Unsuitable:
            continue
    raise RuntimeError(f"no suitable project for {name}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--projects", type=int, default=4)
    parser.add_argument("--size", type=int, default=30, help="facts in each project")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--out", type=Path, required=True, help="the folder to write to")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for number in range(1, args.projects + 1):
        project = make_project(args.seed, args.size, number)
        path = args.out / f"{project.name}.json"
        path.write_text(json.dumps({"rules": RULES, **asdict(project)}, indent=1) + "\n",
                        encoding="utf-8")
        print(path)


if __name__ == "__main__":
    main()
