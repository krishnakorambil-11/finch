"""Turn a made-up project into conversations that tell its facts and causes.

    python research/causal/conversations.py research/data/recording/s2-n30-001.json

prints a project's conversations, to read them. record.py uses them.

Every fact is told once, and every cause once. Each cause is labelled with
when it is told:

    same      in the conversation that tells the effect; so is the cause
    earlier   the same, but the cause itself came up in an earlier one
    later     in a later conversation than the effect

and how:

    outright   "X, because of Y."
    loose      "You remember Y? So X."
    reference  "X. Same reason as Z." where Y is Z's only cause

Traps are causes that someone says are not the reason.
"""

from __future__ import annotations

import json
import random
import sys
from dataclasses import dataclass, field
from pathlib import Path

from generate import COMPONENTS, CONSTRAINTS, DECISIONS, PLACES
from graph import CauseGraph, Fact

CONVERSATIONS = 6

# What people call a fact once it is known, in the order of CONSTRAINTS and
# DECISIONS.
CONSTRAINT_NAMES = [
    "the {} office losing its connection", "the {} auditors wanting everything on paper",
    "the {} team's four-day week", "the {} customer blocking unknown addresses",
    "the traffic charges in {}", "the {} phones having no storage",
    "the {} supplier contract ending", "the shared accounts in {}",
    "the offline scanning in {}", "the {} law on storing names",
]
DECISION_NAMES = [
    "the {}'s data storage", "the {}'s retry rule", "the {}'s deploy schedule",
    "the {}'s language", "the {}'s log setting", "the {}'s export format",
    "the {}'s caching", "the {}'s upload rule", "the {}'s date format",
    "the number of copies of the {}",
]
NAMES = {text.format(place): name.format(place)
         for text, name in zip(CONSTRAINTS, CONSTRAINT_NAMES, strict=True) for place in PLACES}
CONSTRAINT_TEXTS = frozenset(NAMES)
NAMES |= {text.format(component): name.format(component)
          for (_, texts), name in zip(DECISIONS, DECISION_NAMES, strict=True)
          for text in texts for component in COMPONENTS}

REPLIES = ["Got it.", "OK.", "Makes sense.", "Understood.", "Sure.", "Right."]
# Work that isn't a fact about the project.
CHATTER = [
    ("Can you rename that helper to parse_row?", "Done, and I updated the two places that call it."),
    ("The tests are green again.", "Good. It was the missing import."),
    ("Is that warning new?", "No, it was there before. It's harmless."),
    ("Let me grab a coffee, back in five.", "Sure."),
    ("Can you split that function? It's getting long.", "Done. It's two functions now."),
    ("Why did the build fail just now?", "A typo in the last edit. It's fixed."),
    ("Leave the formatting for later.", "OK, I'll only touch the logic."),
    ("Did you push that?", "Not yet. I'll wait until you've read it."),
]


@dataclass(frozen=True)
class Told:
    """Where and how a cause is told."""
    effect: str
    cause: str
    when: str
    how: str
    conversation: int  # From 0.
    same_as: str | None = None  # For a reference: the fact with the same cause.


@dataclass
class Conversations:
    texts: list[str]
    causes: list[Told]
    traps: list[tuple[str, str]]  # Effect, and what isn't its cause.
    told_in: dict[str, int] = field(default_factory=dict)  # Fact, to conversation.


class Unsuitable(Exception):
    """This random draw lacks one of the ways of telling a cause."""


def start_small(text: str) -> str:
    return text[0].lower() + text[1:]


def start_big(text: str) -> str:
    return text[0].upper() + text[1:]


def tell(facts: list[Fact], seed: str) -> Conversations:
    rng = random.Random(f"tell {seed}")
    for _ in range(1000):
        try:
            return _tell(facts, rng)
        except Unsuitable:
            continue
    raise RuntimeError(f"couldn't tell {seed}")


def _tell(facts: list[Fact], rng: random.Random) -> Conversations:
    by_id = {fact.id: fact for fact in facts}
    graph = CauseGraph(facts)
    name = {fact.id: NAMES[fact.text] for fact in facts}
    told_in = {fact.id: i * CONVERSATIONS // len(facts) for i, fact in enumerate(facts)}
    parts: list[list[list[tuple[str, str]]]] = [[] for _ in range(CONVERSATIONS)]
    late: list[list[list[tuple[str, str]]]] = [[] for _ in range(CONVERSATIONS)]
    causes: list[Told] = []
    traps: list[tuple[str, str]] = []
    # Facts whose only cause has been told, so "same reason as" them is clear.
    single: dict[str, str] = {}

    def reply() -> str:
        return rng.choice(REPLIES)

    for fact in facts:
        here = told_in[fact.id]
        text, small = fact.text, start_small(fact.text)
        now, after = [], []
        for cause in fact.causes:
            postpone = here < CONVERSATIONS - 1 and rng.random() < 0.4
            (after if postpone else now).append(cause)
        rng.shuffle(now)

        lines: list[str] = []
        for position, cause in enumerate(now):
            other = None
            when = "same" if told_in[cause] == here else "earlier"
            alike = [other for other, only in single.items() if only == cause]
            if position == 0 and len(fact.causes) == 1 and alike and rng.random() < 0.9:
                how = "reference"
                other = rng.choice(alike)
                lines.append(rng.choice([f"{text}. Same reason as {name[other]}.",
                                         f"Same story as with {name[other]}: {small}."]))
            elif rng.random() < 0.5:
                how = "outright"
                lines.append(
                    rng.choice([f"{text}, because of {name[cause]}.",
                                f"We've decided: {small}. The reason is {name[cause]}."])
                    if position == 0 else f"It's also because of {name[cause]}.")
            else:
                how = "loose"
                lines.append(
                    rng.choice([f"We have {name[cause]} to deal with, so {small}.",
                                f"You remember {name[cause]}? So {small}.",
                                f"Given {name[cause]}, {small}."])
                    if position == 0 else f"{start_big(name[cause])} was part of it too.")
            causes.append(Told(fact.id, cause, when, how, here, other))
        if not now:
            if fact.text in CONSTRAINT_TEXTS:
                lines.append(rng.choice([f"Something to know: {small}.", f"Heads-up: {small}.",
                                         f"I found out today that {small}."]))
            elif after:
                lines.append(rng.choice([f"{text}. Remind me to tell you why.",
                                         f"By the way, {small}.", f"{text} from now on."]))
            else:
                lines.append(rng.choice([f"{text}. No real reason, we just went with it.",
                                         f"By the way, {small}.", f"{text} from now on."]))
        elif len(fact.causes) == 1:
            single[fact.id] = fact.causes[0]

        related = {*graph.why(fact.id), *graph.downstream(fact.id), fact.id}
        unrelated = [f.id for f in facts if f.id < fact.id and f.id not in related]
        if fact.text not in CONSTRAINT_TEXTS and unrelated and rng.random() < 0.25:
            wrong = rng.choice(unrelated)
            traps.append((fact.id, wrong))
            lines.append(rng.choice([f"And no, {name[wrong]} has nothing to do with it.",
                                     f"I thought it was {name[wrong]} at first, but it isn't that."]))
        parts[here].append([(" ".join(lines), reply())])

        for cause in after:
            then = rng.randint(here + 1, CONVERSATIONS - 1)
            if rng.random() < 0.5:
                # Not "I never said why" if another reason was given: that
                # would take the first one back.
                how, line = "outright", (rng.choice([
                    f"There was another reason why {small}: {name[cause]}.",
                    f"About {name[fact.id]}: {name[cause]} was a reason for it as well."])
                    if len(fact.causes) > 1 else rng.choice([
                        f"I never said why {small}. It's because of {name[cause]}.",
                        f"About {name[fact.id]}: the reason was {name[cause]}."]))
            else:
                how, line = "loose", rng.choice([
                    f"Funny, {name[cause]} is what pushed us into {name[fact.id]} back then.",
                    f"If it weren't for {name[cause]}, {name[fact.id]} would look different."])
            causes.append(Told(fact.id, cause, "later", how, then))
            late[then].append([(line, reply())])

    # Only once nothing else depends on them being true.
    for fact in facts:
        if fact.retired:
            late[-1].append([(rng.choice([
                f"{start_big(name[fact.id])}: that's over. It isn't true any more.",
                f"One more thing: {name[fact.id]} no longer applies."]), reply())])

    for when in ("same", "earlier", "later"):
        if sum(c.when == when for c in causes) < 4:
            raise Unsuitable
    for how in ("outright", "loose", "reference"):
        if sum(c.how == how for c in causes) < 2:
            raise Unsuitable
    if len(traps) < 3:
        raise Unsuitable

    texts = []
    for number in range(CONVERSATIONS):
        turns = parts[number] + late[number]
        for chat in rng.sample(CHATTER, 2):
            # Facts stay in order, as some lines need the ones before.
            turns.insert(rng.randint(0, len(parts[number])), [chat])
        texts.append("\n".join(f"Developer: {said}\nClaude: {answer}"
                               for turn in turns for said, answer in turn))
    return Conversations(texts, causes, traps, told_in)


def load(path: Path) -> tuple[list[Fact], Conversations]:
    project = json.loads(path.read_text(encoding="utf-8"))
    facts = [Fact(f["id"], f["text"], tuple(f["causes"]), f["retired"])
             for f in project["facts"]]
    return facts, tell(facts, path.stem)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    _, told = load(Path(sys.argv[1]))
    for number, text in enumerate(told.texts, 1):
        print(f"--- conversation {number}\n{text}\n")
