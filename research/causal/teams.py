"""Made-up bugs that a team of five agents meets on one codebase.

A family is a way of failing: errors that look alike. Which cause is behind a
family, and so which change fixes it, is drawn by lot for each team, so it
can't be worked out without having met it. A repeat has the same cause in
another part of the code, with the error worded differently. A lookalike has
the error of an earlier bug and another cause. A family always has the same
suspects, so what failed for one bug is worth knowing for the next.

    python research/causal/teams.py     shows the practice team
"""

from __future__ import annotations

import random
from dataclasses import dataclass

AGENTS = ROUNDS = 5
OPTIONS, TRIES = 8, 5
REAL_TEAMS = 12
BACKGROUND = 100
KINDS = ("common", "pair", "own", "lookalike", "new")

# Each: three wordings of the error, and three ways people describe it.
FAMILIES = (
    (("LeaseError: lease {n} expired", "lease {n} is no longer held", "cannot renew lease {n}: gone"),
     ("it stops halfway and starts over", "two copies of it run at once", "it goes quiet for a minute, then restarts")),
    (("ChecksumError: block {n} does not match", "bad checksum in block {n}", "checksum of part {n} differs"),
     ("some files come out damaged", "it refuses files that open fine by hand", "it gives up on big files")),
    (("QuotaExceeded: {n} of {n} units used", "over quota by {n}", "request refused, quota {n} reached"),
     ("it's refused although hardly anyone is using it", "it fails near the end of the day", "new users can't use it")),
    (("DeadlockDetected: process {n} waits for {n}", "deadlock found, transaction {n} rolled back", "gave up after deadlock {n}"),
     ("it hangs and then fails when it's busy", "every few hours something is undone", "saving fails now and then")),
    (("SchemaMismatch: field {n} unknown", "schema version {n} not supported", "payload does not fit schema {n}"),
     ("messages from the other side are thrown away", "half of the records are missing a value", "it rejects what it wrote yesterday")),
    (("HandshakeFailure: alert {n}", "tls handshake aborted, code {n}", "peer closed during handshake {n}"),
     ("it can't connect from the new office", "connections fail in bursts", "it works on the second attempt")),
    (("OffsetOutOfRange: offset {n}", "offset {n} not found, starting over", "commit of offset {n} refused"),
     ("it processes the same things twice", "it skipped a batch", "it falls further and further behind")),
    (("HeapExhausted: {n} MB requested", "allocation of {n} MB failed, heap full", "killed: heap above {n} MB"),
     ("it gets slower all day and then dies", "it crashes on the largest customer", "it has to be restarted each morning")),
    (("StaleRead: replica is {n}s behind", "stale value returned, age {n}s", "read rejected as stale ({n}s)"),
     ("people see what they changed jump back", "the numbers differ between two screens", "a deleted entry comes back")),
    (("SignatureInvalid: key {n}", "signature check failed for key {n}", "unsigned or wrong signature, key {n}"),
     ("partners say our calls are refused", "a few webhooks are dropped", "it stopped trusting its own files")),
    (("CursorClosed: cursor {n}", "cursor {n} not open", "fetch from cursor {n} after close"),
     ("long lists stop after a few pages", "the last page is empty", "scrolling fast makes it fail")),
    (("EncodingError: byte {n}", "invalid encoding near byte {n}", "cannot detect encoding, byte {n}"),
     ("names come out with odd signs", "it fails for one country only", "the import stops at the same line")),
    (("ThrottledError: retry in {n}s", "throttled, {n} calls dropped", "too fast: throttled for {n}s"),
     ("it takes ten times as long as last week", "it stops for a while after a burst", "only the first few get through")),
    (("PartitionLost: partition {n}", "partition {n} has no owner", "lost partition {n} during move"),
     ("some customers get no updates", "one worker does everything", "events arrive an hour late")),
    (("ManifestMissing: build {n}", "no manifest for build {n}", "manifest {n} could not be read"),
     ("the page is blank after a release", "old versions keep coming back", "it can't be installed on new machines")),
    (("TokenRejected: token {n}", "token {n} already used", "refresh token {n} refused"),
     ("people are signed out at random", "it asks for the password twice", "it works in one browser only")),
    (("SocketReset: after {n} bytes", "socket reset by peer, {n} sent", "socket {n} dropped mid-write"),
     ("downloads stop near the end", "live updates freeze", "it fails only on slow connections")),
    (("DuplicateKey: {n}", "key {n} exists, duplicate refused", "duplicate row for {n}"),
     ("a customer was charged twice", "saving the same form again fails", "the import stops on the second run")),
    (("ClockSkew: {n}ms ahead", "timestamp in the future, skew {n}ms", "skew of {n}ms not allowed"),
     ("entries are in the wrong order", "a reminder went out a day early", "reports for today are empty")),
    (("SnapshotTorn: page {n}", "torn snapshot, page {n} incomplete", "snapshot unusable at page {n}"),
     ("restoring gives an older state", "the copy can't be opened", "it starts from nothing after a crash")),
    (("PoolTimeout: {n} waiting", "pool empty, {n} in line", "no free slot in pool after {n}s"),
     ("everything stands still at nine", "simple pages time out", "it recovers only when restarted")),
    (("LayoutOverflow: {n}px", "content overflow by {n}px", "overflow: {n}px outside the page"),
     ("the last column is cut off", "the printout has empty pages", "labels sit on top of each other")),
    (("ShardUnbalanced: {n}%", "shard {n} is hot", "unbalanced, shard {n} at limit"),
     ("one group of users has slow pages", "adding machines doesn't help", "it's fine at night and bad at noon")),
    (("CacheMissStorm: {n}/s", "miss rate {n}/s, storm guard on", "storm of misses, {n} per second"),
     ("the site slows down on the hour", "the database is overloaded after a release", "the first visit takes forever")),
)

# What can be wrong in a part, and the change that puts it right.
CAUSES = (
    ("keeps connections open after the other side has closed them", "close idle connections after a minute"),
    ("reads its settings only once, before they are complete", "read the settings again before each run"),
    ("runs its cleanup while work is still going on", "move the cleanup to after the work"),
    ("rounds times to whole seconds", "store times in milliseconds"),
    ("shares one temporary folder between all its workers", "give each worker its own temporary folder"),
    ("treats an empty answer as an error", "accept an empty answer"),
    ("retries at once, and all its workers together", "wait a random time before a retry"),
    ("sorts by name, which isn't unique", "sort by id instead of name"),
    ("writes its log and its data to the same disk", "put the log on another disk"),
    ("starts before the network is ready", "wait for the network at startup"),
    ("keeps using an old version of a shared library", "pin the shared library to the current version"),
    ("compresses data that is compressed already", "turn off the second compression"),
    ("counts in local time, and the servers are in two time zones", "count in UTC"),
    ("leaves out the last item when a batch is exactly full", "correct the check for a full batch"),
    ("asks a copy of the database that lags", "read from the main database"),
    ("forgets the state of a job when it is moved", "save the job's state before it is moved"),
    ("cuts long names at 64 characters", "allow names of 255 characters"),
    ("sends its requests in no fixed order", "number the requests and put them in order"),
    ("runs twice, as it is scheduled in two places", "remove the second schedule"),
    ("holds a lock while it waits for an answer", "release the lock before waiting"),
    ("checks permissions with the wrong account", "check permissions with the caller's account"),
    ("keeps every result in memory until the end", "write results out as they come"),
    ("uses a path that differs between machines", "take the path from the machine's settings"),
    ("ignores the first signal to stop", "stop at the first signal"),
    ("mixes up two fields with similar names", "rename the second field"),
    ("trusts a value that the browser sends", "work the value out on the server"),
    ("stops listening after an hour without traffic", "send a small message every five minutes"),
    ("changes a list while going through it", "go through a copy of the list"),
    ("falls back to test settings when one is missing", "refuse to start when a setting is missing"),
    ("asks for all pages at once", "ask for one page at a time"),
)

PARTS = (
    "invoice export", "photo upload", "search box", "nightly backup", "login page", "price sync", "chart page",
    "mail sender", "stock counter", "address form", "report builder", "map view", "chat window", "coupon check",
    "video player", "calendar feed", "tax module", "order queue", "label printer", "user import", "rating widget",
    "refund job", "audit trail", "news feed", "file preview", "phone bridge", "seat planner", "survey tool",
    "badge scanner", "delivery tracker", "contract archive", "loyalty points", "image resizer", "message relay",
    "session store", "currency table", "help center", "shift roster", "parcel router", "signup wizard")

# The last one is for practice.
REPOS = ("harbor", "juniper", "lantern", "meadow", "orchard", "pelican", "ridge", "saddle", "thicket", "umber",
         "violet", "willow", "quarry")
OTHER_REPOS = ("basalt", "cinder", "dapple", "ember", "fennel")

COMMON, PAIR, OWN, LOOKALIKES, NEW = 2, 2, 2, 4, 3


@dataclass(frozen=True)
class Case:
    """One bug that one agent meets."""
    kind: str
    family: int
    cause: int
    agent: int
    part: str
    error: str
    symptom: str
    suspects: tuple[int, ...]  # Causes; the changes offered are those that fix them.

    @property
    def changes(self) -> list[str]:
        """Without letters or numbers: they differ from bug to bug, so they
        would make records misleading in a way that real code doesn't."""
        return [CAUSES[c][1] for c in self.suspects]

    @property
    def answer(self) -> str:
        return CAUSES[self.cause][1]


@dataclass(frozen=True)
class Team:
    name: str
    cases: tuple[Case, ...]  # In the order they are met.

    def met_before(self, turn: int) -> list[int]:
        """The earlier turns with the same cause."""
        return [n for n in range(turn) if self.cases[n].cause == self.cases[turn].cause]


def assign(rng: random.Random, slots: list[tuple[int, int]], rounds: dict, families: list[int]):
    """Put the bugs that aren't common into the free (round, agent) slots."""
    pairs = [("pair", k) for k in range(PAIR) for _ in range(2)]
    own = [("own", k) for k in range(OWN) for _ in range(2)]
    # Two look like the common bugs, one like a pair's, and one like an own one.
    likes = [("lookalike", f) for f in (families[0], families[1], families[2], families[4])]
    others = pairs + own + likes + [("new", k) for k in range(NEW)]
    while True:
        rng.shuffle(others)
        put = dict(zip(slots, others, strict=True))
        where: dict = {}
        for slot, bug in put.items():
            where.setdefault(bug, []).append(slot)
        fine = all(a[0] != b[0] and (a[1] == b[1]) == (kind == "own")
                   for (kind, _), places in where.items() if len(places) == 2 for a, b in [places])
        seen = {families[2]: where["pair", 0], families[4]: where["own", 0], **rounds}
        # Somebody else must have met the family in an earlier round.
        if fine and all(any(r < slot[0] and a != slot[1] for r, a in seen[f])
                        for _, f in likes for slot in where["lookalike", f]):
            return put


def make_team(name: str) -> Team:
    rng = random.Random(f"team {name}")
    families = rng.sample(range(len(FAMILIES)), COMMON + PAIR + OWN + NEW)
    causes = rng.sample(range(len(CAUSES)), len(families) + LOOKALIKES)
    # Every agent meets both common bugs, one in each round.
    first = rng.sample(range(AGENTS), AGENTS)
    shift = rng.randrange(1, AGENTS)
    second = first[shift:] + first[:shift]
    rounds = {families[k]: list(enumerate(agents)) for k, agents in enumerate((first, second))}
    slots = [(r, a) for r in range(ROUNDS) for a in range(AGENTS) if a not in (first[r], second[r])]
    put = assign(rng, slots, rounds, families)
    for k in range(COMMON):
        put |= {slot: ("common", k) for slot in rounds[families[k]]}

    start = {"common": 0, "pair": COMMON, "own": COMMON + PAIR, "new": COMMON + PAIR + OWN}
    parts, spare = iter(rng.sample(PARTS, AGENTS * ROUNDS)), iter(causes[len(families):])
    # A lookalike's cause is among the suspects of the family it looks like.
    true = {f: [c] for f, c in zip(families, causes)}
    for kind, f in sorted({b for b in put.values() if b[0] == "lookalike"}):
        true[f].append(next(spare))
    suspects = {f: own + rng.sample([c for c in range(len(CAUSES)) if c not in own], OPTIONS - len(own))
                for f, own in true.items()}
    wordings: dict[int, int] = {}
    cases = []
    for r in range(ROUNDS):
        for agent in rng.sample(range(AGENTS), AGENTS):
            kind, k = put[r, agent]
            if kind == "lookalike":
                family, cause = k, true[k][1]
            else:
                family, cause = families[start[kind] + k], causes[start[kind] + k]
            # Not the same words twice in a row.
            n = rng.choice([n for n in range(3) if n != wordings.get(family)])
            wordings[family] = n
            options = rng.sample(suspects[family], OPTIONS)
            error = FAMILIES[family][0][n]
            while "{n}" in error:
                error = error.replace("{n}", str(rng.randrange(11, 990)), 1)
            cases.append(Case(kind, family, cause, agent, next(parts), error, rng.choice(FAMILIES[family][1]),
                              tuple(options)))
    return Team(name, tuple(cases))


def teams(practice: bool = False) -> list[Team]:
    return [make_team(name) for name in (REPOS[REAL_TEAMS:] if practice else REPOS[:REAL_TEAMS])]


def task(case: Case) -> str:
    return (f"There's a bug in the {case.part}: {case.symptom}. The log says:\n\n{case.error}\n\n"
            f"Changes to the {case.part} you can try:\n"
            + "\n".join(f"- {change}" for change in case.changes))


def output(case: Case, change: str) -> str:
    """What the tests print after a change."""
    rng = random.Random(f"{case.part} {case.error} {change}")
    module = case.part.replace(" ", "_")
    names = rng.sample(["load", "prepare", "collect", "write_out", "finish", "report", "cleanup", "resume",
                        "parse", "limits", "empty", "large"], 9)
    lines = [f"tests/test_{module}.py::test_{n} PASSED [{rng.randrange(5, 900)}ms]" for n in names]
    if change == case.answer:
        return "\n".join([f"$ run-tests {module}", *lines, f"tests/test_{module}.py::test_reported_bug PASSED",
                          "10 passed", "", f"The bug is gone. Cause: the {case.part} {CAUSES[case.cause][0]}."])
    trace = [f"  File \"{module}/{n}.py\", line {rng.randrange(10, 400)}, in {n}" for n in names[:5]]
    return "\n".join([f"$ run-tests {module}", *lines, f"tests/test_{module}.py::test_reported_bug FAILED",
                      "Traceback:", *trace, case.error, "1 failed, 9 passed", "",
                      "The bug is still there. The change was undone."])


def background(team: Team) -> list[dict[str, str]]:
    """Bugs of other codebases, from families this team never meets. So they
    are irrelevant, but they never mislead."""
    rng = random.Random(f"background {team.name}")
    met = {c.family for c in team.cases}
    free = [f for f in range(len(FAMILIES)) if f not in met]
    records = []
    for n in range(BACKGROUND):
        errors, symptoms = FAMILIES[free[n % len(free)]]
        cause, *tried = rng.sample(CAUSES, 4)
        part = rng.choice(PARTS)
        records.append({
            "error": f"{part}: {rng.choice(symptoms)}. " + rng.choice(errors).replace("{n}", str(rng.randrange(11, 990))),
            "status": "fixed", "cause": f"the {part} {cause[0]}", "fix": cause[1],
            "attempts": [t[1] for t in tried[:rng.randrange(4)]], "repo": rng.choice(OTHER_REPOS)})
    rng.shuffle(records)
    return records


if __name__ == "__main__":
    for team in teams(practice=True):
        for turn, case in enumerate(team.cases):
            print(f"{turn:2} agent {case.agent} {case.kind:9} family {case.family:2} cause {case.cause:2} "
                  f"seen {len(team.met_before(turn))}  {case.part}: {case.error}")
        print("\n" + task(team.cases[0]) + "\n\n" + output(team.cases[0], team.cases[0].changes[0]))
