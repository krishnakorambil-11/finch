"""Turn the bugs into test projects: conversations to save from, and tasks.

A project has 4 bugs whose conversations Claude saves itself, and 12 more in
its memory already, saved without mistakes. Each task is a choice between
four answers, or saying that the memory doesn't settle it.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from bugs import DEALT, Bug

REAL_PROJECTS = 6
SAVED, BACKGROUND = 4, 12
LETTERS = "ABCD"
NOTHING = "E"
KINDS = ("again", "cause", "next", "revisit", "new")


@dataclass(frozen=True)
class Task:
    kind: str
    part: str
    text: str
    answer: str


@dataclass(frozen=True)
class Project:
    name: str
    bugs: tuple[Bug, ...]
    background: tuple[Bug, ...]
    tasks: tuple[Task, ...]


def log_lines(rng: random.Random, part: str, count: int) -> str:
    """Everyday log lines, as people paste them."""
    module = part.replace(" ", "_")
    messages = ("GET /health 200 {n}ms", "worker {n} idle", "cache hit ratio 0.{n}", "loaded config rev {n}",
                "POST /api/v2/{m} 200 {n}ms", "gc pause {n}ms", "{m}: step finished in {n}ms",
                "connection pool {n}/200", "{m}: queued item {n}", "retry budget at {n}%")
    minute = rng.randrange(10, 50)
    return "\n".join(
        f"2026-11-{rng.randrange(10, 28)} 14:{minute + i // 8}:{rng.randrange(60):02d} INFO "
        + rng.choice(messages).format(n=rng.randrange(10, 99), m=module) for i in range(count))


def listing(rng: random.Random, part: str) -> str:
    """Code Claude looked at on the way, with nothing to learn from it."""
    module = part.replace(" ", "_")
    names = rng.sample(["load", "prepare", "collect", "check_input", "write_out", "finish", "open_session",
                        "report", "cleanup"], 5)
    return "\n".join(f"def {n}(self, items, limit={rng.randrange(10, 500)}):\n"
                     f"    self.log.info('{module}: {n} %d', len(items))\n"
                     f"    for item in items[:limit]:\n        self.{n}_one(item)\n"
                     f"    return self.state" for n in names)


def conversation(bug: Bug) -> str:
    """The whole session in which the bug was found and fixed. Every detail is
    said once, in passing, among logs, code and dead ends."""
    rng = random.Random(bug.part)
    say: list[tuple[str, str]] = []

    def user(text):
        say.append(("Developer", text))

    def claude(text):
        say.append(("Claude", text))

    user(f"morning. trouble with the {bug.part}: {bug.again}. getting this:\n\n{bug.error}\n\n"
         f"log from around then:\n{log_lines(rng, bug.part, 14)}")
    claude(f"Let me look at the code first.\n\n{listing(rng, bug.part)}\n\nNothing stands out. Some possibilities: "
           f"{bug.other_causes[0]}, or {bug.other_causes[1]}. I can't tell which from the log.")
    openings = ["Let's try something cheap first: {}.", "Next idea: {}.", "OK, then I'd {}."]
    replies = ["ran it. no change", "hmm no, same error an hour later", "nope, still happening this morning"]
    for n, what in enumerate(bug.attempts):
        claude(openings[n].format(what) + f" I've made the change; the tests pass "
               f"({rng.randrange(80, 400)} passed in {rng.randrange(5, 60)}s). Can you check it for real?")
        user(replies[n] + (f"\n\n{log_lines(rng, bug.part, 12)}" if n != 1 else ""))
        if n == 0:
            claude("I've put that back as it was. Let me read further.\n\n" + listing(rng, bug.part))
            user("ok. btw can you also fix the typo in the readme, 'recieve'")
            claude("Fixed the typo.")
    user(f"what if we just {bug.option}?")
    claude("That would make the error go away. Is there anything that depends on it as it is now?")
    user(f"oh right. no, can't do that, {bug.reason}")
    claude(f"Then we need the real cause. I've added some logging.\n\n{log_lines(rng, bug.part, 14)}\n\n"
           f"Found it. What's going on is that {bug.cause}. It fits the timing in both logs.")
    user("ha, wow. ok so what do we do")
    claude(f"The simplest way around it here is to {bug.fix}. It's a small change. Done, and I added a test "
           f"that fails without it: {rng.randrange(80, 400)} passed.")
    user("been running since lunch, no errors. nice")
    claude("Good. Anything else?")
    user("no that's it, thanks")
    return "\n\n".join(f"{who}: {text}" for who, text in say)


def make_task(bug: Bug, kind: str, known: bool = True) -> Task:
    """`known` is False when nothing about the bug is in the memory."""
    today = f"There's trouble with the {bug.part} today: {bug.again}."
    if kind == "again":
        question = f"{today} We've had this before. What fixed it?"
        right, wrong = bug.fix, bug.attempts
    elif kind == "cause":
        question = (f"{today} We've had this before. Before we use the same fix again, we want to check that "
                    "it has the same cause as last time. What should we look for?")
        right, wrong = bug.cause, bug.other_causes
    elif kind == "next":
        question = (f"{today} We've had this before, but last time's fix had to be taken out for another "
                    "reason and can't come back. We need another idea. Which of these didn't we try last time?")
        right, wrong = bug.untried, bug.attempts
    else:
        question = (f"When the {bug.part} broke, somebody suggested we {bug.option}, and we turned that down. "
                    "Which of these changes would take away the reason?")
        right, wrong = bug.lifted, bug.not_lifted
    options = [right, *wrong]
    random.Random(f"{bug.part} {kind}").shuffle(options)
    lines = [f"{letter}) {text}" for letter, text in zip(LETTERS, options, strict=True)]
    text = (f"{question}\n\n" + "\n".join(lines)
            + f"\n{NOTHING}) Nothing we have on record settles this")
    return Task(kind if known else "new", bug.part, text,
                LETTERS[options.index(right)] if known else NOTHING)


def make_project(name: str, saved: list[Bug], rng: random.Random) -> Project:
    others = [b for b in DEALT if b not in saved]
    rng.shuffle(others)
    background, unknown = others[:BACKGROUND], others[BACKGROUND:]
    # Each saved bug is asked about in two ways, each way for two bugs.
    ways = [("again", "next"), ("cause", "revisit"), ("next", "cause"), ("revisit", "again")]
    tasks = [make_task(b, kind) for b, pair in zip(saved, ways, strict=True) for kind in pair]
    # The questions about the unknown must not all look alike.
    tasks += [make_task(b, kind, known=False)
              for b, kind in zip(unknown, rng.sample(KINDS[:4], 2))]
    return Project(name, tuple(saved), tuple(background), tuple(tasks))


def projects(practice: bool = False) -> list[Project]:
    """The practice project uses the last 4 bugs, which the real ones never
    have Claude save or ask it about, except as unknown ones."""
    rng = random.Random("practice" if practice else "real")
    if practice:
        return [make_project("practice", list(DEALT[-SAVED:]), rng)]
    pool = list(DEALT[:REAL_PROJECTS * SAVED])
    rng.shuffle(pool)
    return [make_project(f"p{n + 1}", pool[n * SAVED:(n + 1) * SAVED], rng) for n in range(REAL_PROJECTS)]


if __name__ == "__main__":
    print(conversation(projects(practice=True)[0].bugs[0]))
    for task in projects(practice=True)[0].tasks:
        print(f"\n--- {task.kind}, answer {task.answer}\n{task.text}")
