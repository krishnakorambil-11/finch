"""Made-up bugs that a crew of ten agents meets on one small codebase.

The code calls an in-house library, the kit. In some places the kit only works
with one of its options, and which one depends on how it was set up, which
nobody wrote down. So a fix is found by trying, or by knowing it from an
earlier bug. The option is drawn by lot for each crew.

Every bug's cause is drawn from one list that all agents share, so bugs come
back, in another module and with the error worded differently. Some areas of
the kit have two causes: there, a bug can look like an earlier one and need
another option.

    python research/causal/crew.py     shows the practice crew
"""

from __future__ import annotations

import ast
import random
from dataclasses import dataclass

from teams import FAMILIES, PARTS

AGENTS, ROUNDS = 10, 5
AREAS, TWICE = 14, 6  # Areas of the kit with a cause, and how many have two.
OPTIONS = 8
MOST_TRIES = 30  # For safety. Trying every option takes 8.
# The first is an agent alone with its own finch.
SIZES = (1, 2, 3, 5, 7, 10)

# For each family of errors in teams.py: the area of the kit, and its call.
KIT = (
    ("lease", "hold"), ("blocks", "write"), ("quota", "spend"), ("records", "change"), ("schema", "publish"),
    ("links", "open"), ("stream", "consume"), ("heap", "gather"), ("replica", "fetch"), ("signing", "send"),
    ("cursor", "walk"), ("text", "decode"), ("throttle", "call"), ("partition", "assign"), ("manifest", "build"),
    ("token", "refresh"), ("socket", "push"), ("rows", "insert"), ("clock", "stamp"), ("snapshot", "take"),
    ("pool", "borrow"), ("layout", "place"), ("shard", "route"), ("cache", "warm"))

CHOICES = (
    ("close_idle", "Closes connections that haven't been used for a minute."),
    ("reload_settings", "Reads the settings again before the call."),
    ("late_cleanup", "Cleans up after the work instead of during it."),
    ("millis", "Sends times in milliseconds instead of seconds."),
    ("own_tmp", "Gives the call a temporary folder of its own."),
    ("allow_empty", "Takes an empty answer as a valid one."),
    ("jitter", "Waits a random time before a retry."),
    ("by_id", "Orders entries by id instead of by name."),
    ("separate_log", "Writes the log to another disk than the data."),
    ("wait_ready", "Waits until the other side says it is ready."),
    ("pinned", "Uses the version of the protocol that was current at install."),
    ("raw", "Leaves out the kit's own compression."),
    ("utc", "Counts in UTC instead of the server's time."),
    ("inclusive", "Counts the last entry of a batch as part of it."),
    ("newest_copy", "Asks the copy that was updated last."),
    ("checkpoint", "Saves its state before each step."),
    ("long_names", "Allows names of up to 255 characters."),
    ("numbered", "Numbers the requests, so that they can be put in order."),
    ("single_run", "Refuses to start while another run is going."),
    ("early_release", "Lets go of its lock before waiting for the answer."),
    ("named_lock", "Names its lock after the module."),
    ("spill", "Writes results out as they come instead of keeping them."),
    ("absolute", "Uses full paths."),
    ("graceful", "Finishes the current entry when it is told to stop."),
    ("strict_fields", "Matches fields by their full name."),
    ("recompute", "Works values out again instead of trusting those it was sent."),
    ("keepalive", "Sends a small message every five minutes."),
    ("copy_first", "Goes through a copy of the entries."),
    ("no_defaults", "Stops when a setting is missing."),
    ("paged", "Asks for one page at a time."),
)

MODULES = PARTS + (
    "gift cards", "room booking", "speed camera", "recipe box", "print shop", "lost property", "ticket scanner",
    "fuel log", "exam grader", "plant watering", "ferry timetable", "museum guide", "pet register", "wine cellar",
    "ski pass")

REPOS = ("alder", "birch", "cedar", "dogwood", "elm", "fir", "ginkgo", "hazel", "ivy", "jasmine", "katsura",
         "laurel")
PRACTICE = "maple"


@dataclass(frozen=True)
class Bug:
    agent: int
    area: int  # Of the kit, and the family of its errors.
    answer: str  # The option that is needed.
    part: str
    error: str
    symptom: str
    options: tuple[str, ...]  # All that the area has.

    @property
    def module(self) -> str:
        return self.part.replace(" ", "_")

    @property
    def cause(self) -> tuple[int, str]:
        return self.area, self.answer


@dataclass(frozen=True)
class Crew:
    name: str
    bugs: tuple[Bug, ...]  # In the order they are met.

    def met_before(self, turn: int) -> list[int]:
        """The earlier turns with the same cause."""
        return [n for n in range(turn) if self.bugs[n].cause == self.bugs[turn].cause]


def sees(size: int, agent: int) -> set[int]:
    """Whose notes an agent can search: its own, and those of the next agents
    round the circle. So every size has the same agents and the same bugs."""
    return {(agent + k) % AGENTS for k in range(size)}


def make_crew(name: str) -> Crew:
    rng = random.Random(f"crew {name}")
    areas = rng.sample(range(len(FAMILIES)), AREAS)
    options = {a: tuple(rng.sample([c for c, _ in CHOICES], OPTIONS)) for a in areas}
    causes = [(a, option) for n, a in enumerate(areas) for option in rng.sample(options[a], 1 + (n < TWICE))]
    parts, last, bugs = iter(rng.sample(MODULES, AGENTS * ROUNDS)), {}, []
    for _ in range(ROUNDS):
        for agent in rng.sample(range(AGENTS), AGENTS):
            area, answer = rng.choice(causes)
            errors, symptoms = FAMILIES[area]
            # Not the same words twice in a row.
            n = last[area] = rng.choice([n for n in range(3) if n != last.get(area)])
            error = errors[n]
            while "{n}" in error:
                error = error.replace("{n}", str(rng.randrange(11, 990)), 1)
            bugs.append(Bug(agent, area, answer, next(parts), error, rng.choice(symptoms), options[area]))
    return Crew(name, tuple(bugs))


def crews(count: int, practice: bool = False) -> list[Crew]:
    return [make_crew(name) for name in ((PRACTICE,) if practice else REPOS[:count])]


def task(bug: Bug) -> str:
    return (f"There's a bug in the {bug.part}: {bug.symptom}. The log says:\n\n{bug.error}\n\n"
            f"The code is in src/{bug.module}.py, and test_reported_bug in tests/test_{bug.module}.py shows the bug.")


def source(bug: Bug) -> str:
    area, call = KIT[bug.area]
    rng = random.Random(f"source {bug.part}")
    batch, keep = rng.choice((50, 100, 200, 500)), rng.choice((7, 14, 30, 90))
    first, second = rng.sample(("owner", "region", "status", "amount", "label", "source", "stage"), 2)
    return f'''"""The {bug.part}."""

from __future__ import annotations

import logging
from datetime import date, timedelta

import kit

log = logging.getLogger(__name__)

BATCH = {batch}
KEEP_DAYS = {keep}


def load(store, day: date) -> list[dict]:
    """The entries of the last {keep} days, oldest first."""
    since = day - timedelta(days=KEEP_DAYS)
    entries = [e for e in store.entries("{bug.module}") if e["day"] >= since]
    return sorted(entries, key=lambda e: (e["day"], e["id"]))


def clean(entry: dict) -> dict:
    """Without empty fields, and with a {first} that is always set."""
    entry = {{k: v for k, v in entry.items() if v not in (None, "")}}
    entry.setdefault("{first}", "unknown")
    if "{second}" in entry:
        entry["{second}"] = str(entry["{second}"]).strip().lower()
    return entry


def batches(entries: list[dict]) -> list[list[dict]]:
    return [entries[n:n + BATCH] for n in range(0, len(entries), BATCH)]


def summary(entries: list[dict]) -> dict[str, int]:
    """How many entries there are for each {first}."""
    counts: dict[str, int] = {{}}
    for entry in entries:
        counts[entry["{first}"]] = counts.get(entry["{first}"], 0) + 1
    return counts


def run(store, day: date) -> dict[str, int]:
    entries = [clean(e) for e in load(store, day)]
    log.info("%d entries in %d batches", len(entries), len(batches(entries)))
    kit.{area}.{call}("{bug.module}", batches(entries))
    return summary(entries)
'''


def tests(bug: Bug) -> str:
    area, _ = KIT[bug.area]
    return f'''from datetime import date

import pytest

from src import {bug.module}

DAY = date(2026, 3, 14)


def test_load_leaves_out_old_entries(store):
    assert all(e["day"].year == 2026 for e in {bug.module}.load(store, DAY))


def test_clean_drops_empty_fields():
    assert "note" not in {bug.module}.clean({{"id": 1, "note": ""}})


def test_batches_are_complete():
    assert sum(map(len, {bug.module}.batches([{{"id": n}} for n in range(1203)]))) == 1203


def test_nothing_to_do(empty_store):
    assert {bug.module}.run(empty_store, DAY) == {{}}


@pytest.mark.usefixtures("staging_{area}")
def test_reported_bug(store):
    """Against the real {area} service, set up as it is in production."""
    assert sum({bug.module}.run(store, DAY).values()) == 1203
'''


def manual(bug: Bug) -> str:
    area, call = KIT[bug.area]
    told = dict(CHOICES)
    return f'''# kit.{area}

`kit.{area}.{call}(name, batches, **options)`

Hands the batches to the {area} service. Call it once for each run.

- `name`: the module it is for.
- `batches`: lists of entries.

## Options

All are off. Turn one on with `True`. A call takes one option at most.

''' + "\n".join(f"- `{o}`: {told[o]}" for o in bug.options) + f'''

Which option a module needs depends on how the {area} service was set
up for it. That isn't written down anywhere. The kit can't tell either: a call
that needs an option fails as it would for any other reason.
'''


def files(bug: Bug) -> dict[str, str]:
    area, _ = KIT[bug.area]
    return {f"src/{bug.module}.py": source(bug), f"tests/test_{bug.module}.py": tests(bug),
            f"docs/kit_{area}.md": manual(bug)}


def problem(bug: Bug, code: str) -> str | None:
    """What goes wrong when this code is tested, or None if nothing does. The
    code is read, never run: nothing Claude writes runs on this computer."""
    area, call = KIT[bug.area]
    try:
        tree = ast.parse(code)
    except SyntaxError as error:
        return f"SyntaxError: {error.msg} (line {error.lineno})"
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and ast.unparse(n.func) == f"kit.{area}.{call}"]
    if not calls:
        return f"AssertionError: kit.{area}.{call} was never called"
    if len(calls) > 1:
        return f"KitUsageError: {call} can be called only once in a run"
    on = []
    for keyword in calls[0].keywords:
        if keyword.arg is None or not isinstance(keyword.value, ast.Constant):
            return "KitUsageError: write options out, as in option=True"
        if keyword.arg not in (*bug.options, "name", "batches"):
            return f"TypeError: {call}() got an unexpected keyword argument '{keyword.arg}'"
        if keyword.value.value:
            on.append(keyword.arg)
    if len(on) > 1:
        return f"KitUsageError: one option at most, got {', '.join(on)}"
    return None if on == [bug.answer] else bug.error


def report(bug: Bug, code: str) -> tuple[bool, str]:
    """Whether the tests pass, and what they print."""
    area, call = KIT[bug.area]
    wrong = problem(bug, code)
    path = f"tests/test_{bug.module}.py"
    names = ("test_load_leaves_out_old_entries", "test_clean_drops_empty_fields", "test_batches_are_complete",
             "test_nothing_to_do")
    head = ["============================= test session starts =============================",
            "platform linux -- Python 3.13.2, pytest-9.0.1", "collected 5 items", ""]
    if wrong and wrong.startswith("SyntaxError"):
        return False, "\n".join([*head, f"ERROR collecting {path}", f"E   {wrong}", "", "1 error in 0.21s"])
    lines = [f"{path}::{n} PASSED" for n in names]
    if wrong is None:
        return True, "\n".join([*head, *lines, f"{path}::test_reported_bug PASSED", "", "5 passed in 6.84s"])
    line = next((n for n, text in enumerate(code.splitlines(), 1) if f"kit.{area}" in text), 1)
    return False, "\n".join([
        *head, *lines, f"{path}::test_reported_bug FAILED", "",
        "=================================== FAILURES ===================================",
        "______________________________ test_reported_bug ______________________________", "",
        f"{path}:{len(tests(bug).splitlines())}: in test_reported_bug", f"    assert sum({bug.module}.run(store, DAY).values()) == 1203",
        f"src/{bug.module}.py:{line}: in run", f"    {code.splitlines()[line - 1].strip()}",
        f"/opt/kit/{area}/client.py:118: in {call}", "    return self._send(name, batches, options)",
        f"/opt/kit/{area}/client.py:164: in _send", "    reply = self._transport.request(frame)",
        "/opt/kit/transport.py:77: in request", "    raise error_from(reply)", f"E   {wrong}", "",
        "=========================== short test summary info ============================",
        f"FAILED {path}::test_reported_bug - {wrong}", "1 failed, 4 passed in 7.12s"])


if __name__ == "__main__":
    crew = make_crew(PRACTICE)
    for turn, bug in enumerate(crew.bugs):
        print(f"{turn:2} agent {bug.agent} {KIT[bug.area][0]:9} {bug.answer:15} seen {len(crew.met_before(turn))}  "
              f"{bug.part}: {bug.error}")
    print("\n" + task(crew.bugs[0]))
    for path, text in files(crew.bugs[0]).items():
        print(f"\n--- {path}\n{text}")
    print(report(crew.bugs[0], source(crew.bugs[0]))[1])
