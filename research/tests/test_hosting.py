"""The test of team size. None of this starts a real Claude session."""

import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

import pytest

import hosting
import report_hosting
from bench import add_code
from crew import (AGENTS, CHOICES, KIT, MODULES, MOST_TRIES, OPTIONS, PRACTICE, REPOS, ROUNDS, SIZES, crews, files,
                  make_crew, problem, report, sees, source, task)
from teams import FAMILIES

FAKE = [sys.executable, str(Path(__file__).with_name("fake_crew.py"))]
EVERY = [make_crew(name) for name in (*REPOS, PRACTICE)]


@pytest.mark.parametrize("crew", EVERY, ids=(*REPOS, PRACTICE))
def test_a_crew_meets_fair_bugs(crew):
    assert len(crew.bugs) == len({b.module for b in crew.bugs}) == AGENTS * ROUNDS
    assert crew == make_crew(crew.name)
    options = {}
    for turn, bug in enumerate(crew.bugs):
        if turn % AGENTS == 0:
            assert {b.agent for b in crew.bugs[turn:turn + AGENTS]} == set(range(AGENTS))
        assert bug.answer in bug.options and len(set(bug.options)) == OPTIONS
        assert options.setdefault(bug.area, bug.options) == bug.options
        alike = [b for b in crew.bugs[:turn] if b.area == bug.area]
        if alike:
            assert re.sub(r"\d+", "", alike[-1].error) != re.sub(r"\d+", "", bug.error)
        for n in crew.met_before(turn):
            assert n < turn and crew.bugs[n].cause == bug.cause
        # Nothing the agent can read says which option it is.
        for text in (task(bug), source(bug), files(bug)[f"tests/test_{bug.module}.py"]):
            assert not any(f"{o}=" in text or f"`{o}`" in text for o in bug.options)


def test_answers_are_drawn_evenly():
    places = Counter(b.options.index(b.answer) for c in EVERY for b in c.bugs)
    assert set(places) == set(range(OPTIONS)) and max(places.values()) < 150  # Of 650, about 81 each.
    assert len(dict(CHOICES)) == 30 and len(KIT) == len(FAMILIES) and len(set(MODULES)) == len(MODULES)
    assert PRACTICE not in {c.name for c in crews(12)} and [c.name for c in crews(9, practice=True)] == [PRACTICE]


def test_bigger_teams_see_more_of_the_same():
    for agent in range(AGENTS):
        seen = [sees(size, agent) for size in SIZES]
        assert seen[0] == {agent} and seen[-1] == set(range(AGENTS))
        assert all(a < b for a, b in zip(seen, seen[1:]))
    assert sees(0, 3) == set()


def changed(bug, new):
    line = next(x for x in source(bug).splitlines() if x.strip().startswith("kit."))
    return source(bug).replace(line, line[:-1] + f", {new})")


def test_only_the_right_option_passes():
    bug = EVERY[0].bugs[0]
    wrong = next(o for o in bug.options if o != bug.answer)
    assert problem(bug, source(bug)) == bug.error
    assert problem(bug, changed(bug, f"{bug.answer}=True")) is None
    assert problem(bug, changed(bug, f"{wrong}=True")) == bug.error
    assert problem(bug, changed(bug, f"{bug.answer}=False")) == bug.error
    # No way to find out faster than one option at a time.
    assert "one option at most" in problem(bug, changed(bug, f"{bug.answer}=True, {wrong}=True"))
    assert "write options out" in problem(bug, changed(bug, "**{o: True}"))
    assert "unexpected keyword" in problem(bug, changed(bug, "magic=True"))
    assert "SyntaxError" in problem(bug, "def (")
    assert "never called" in problem(bug, "x = 1")
    twice = changed(bug, f"{bug.answer}=True") + changed(bug, f"{wrong}=True")
    assert "only once" in problem(bug, twice)
    assert "5 passed" in report(bug, changed(bug, f"{bug.answer}=True"))[1]
    assert bug.error in report(bug, source(bug))[1]


class Server:
    """Keeps the tools, to call them directly."""

    def tool(self):
        return lambda function: setattr(self, function.__name__, function)


def test_a_try_is_a_test_run_after_a_change(tmp_path):
    bug, server, log = EVERY[0].bugs[0], Server(), tmp_path / "log.json"
    add_code(server, bug, log)
    path = server.list_files()[0]
    assert "1 failed" in server.run_tests() and not log.exists()  # Nothing changed yet.
    line = next(x for x in source(bug).splitlines() if x.strip().startswith("kit."))
    wrong = next(o for o in bug.options if o != bug.answer)
    server.edit_file(path, line, line[:-1] + f", {wrong}=True)")
    server.run_tests()
    server.run_tests()
    assert json.loads(log.read_text()) == [False]
    server.edit_file(path, wrong, bug.answer)
    assert "5 passed" in server.run_tests()
    assert json.loads(log.read_text()) == [False, True]
    with pytest.raises(Exception, match="another team"):
        server.edit_file(server.list_files()[1], "date", "x")
    with pytest.raises(Exception, match="not once"):
        server.edit_file(path, "entries", "x")


def test_the_safety_limit(tmp_path):
    bug, server, log = EVERY[0].bugs[0], Server(), tmp_path / "log.json"
    add_code(server, bug, log)
    path = server.list_files()[0]
    batch = next(x for x in source(bug).splitlines() if x.startswith("BATCH = "))
    for n in range(MOST_TRIES + 1):
        now = f"BATCH = {n + 1}  # {n}"
        server.edit_file(path, batch, now)
        batch = now
        if n < MOST_TRIES:
            assert "1 failed" in server.run_tests()
    with pytest.raises(Exception, match="closed for today"):
        server.run_tests()
    assert len(json.loads(log.read_text())) == MOST_TRIES


def row(crew, size, turn, tries, sent, **more):
    return {"crew": crew, "size": size, "turn": turn, "tries": tries, "solved": True, "output_tokens": 0,
            "met_self": False, "met_teammate": False, "met_anyone": False, "steps": [{"size": sent, "calls": []}]} | more


def test_scoring_follows_the_plan():
    tries = {0: 5, 1: 5, 2: 4, 3: 3, 5: 2.05, 7: 2, 10: 2}
    results = report_hosting.Results([
        row(c, size, turn, t, 20_000 + 2000 * t + 100 * turn) for c in "abc" for size, t in tries.items() for turn in (0, 1)])
    assert results.saved(5, report_hosting.tries)[0] == pytest.approx(2.95)
    assert results.levels_off() == 5
    assert results.better(3) == pytest.approx([0.4] * 3) and results.better(1) == [0] * 3
    # Opus: 6000 tokens fewer at $5 a million is 3 cents a bug, from 7 agents on.
    assert results.month(10, 100) == pytest.approx(30) and results.month(1, 100) == 0
    assert results.month(4, 100) == pytest.approx(4 * 100 * (0.02 + 0.0295) / 2)
    assert results.pays_from(5.9, 100) == 3 and results.pays_from(6, 10) is None
    # Only what each team met itself counts.
    assert results.saved(5, report_hosting.tries, report_hosting.met_teammate)[1] == float("inf")


def test_reading_notes_is_counted_apart():
    r = row("a", 2, 0, 1, 0, steps=[
        {"size": 1000, "calls": [["search_debug", 100, 900]]},
        {"size": 2000, "calls": [["read_file", 0, 500], ["read_debug", 0, 500]]},
        {"size": 3000, "calls": []}])
    # 900 of the first 1000 new tokens, sent once more, and half of the next.
    assert report_hosting.reading(r) == pytest.approx(900 * 1.1 + 500)
    assert report_hosting.tokens(r) == 3000 + 300


@pytest.mark.skipif("FINCH_FOLDER" not in os.environ, reason="needs FINCH_FOLDER, with finch's server and engine")
def test_agents_learn_from_the_teammates_they_see(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(sys, "path", sys.path[:])
    crew, turns = make_crew(PRACTICE), 24
    short = type(crew)(crew.name, crew.bugs[:turns])
    monkeypatch.setattr(hosting, "crews", lambda count, practice: [short])
    monkeypatch.setattr(hosting, "SETUPS", (0, 1, 3, 10))
    arguments = ["--finch", os.environ["FINCH_FOLDER"], "--out", str(tmp_path), "--practice"]
    hosting.main(arguments, FAKE)
    assert "would start 96" in capsys.readouterr().out and not (tmp_path / "stores").exists()
    hosting.main([*arguments, "--yes"], FAKE)
    rows = {(r["size"], r["turn"]): r for r in hosting.read_results(tmp_path)}
    assert len(rows) == 96 and all(r["solved"] for r in rows.values())
    helped = 0
    for turn, bug in enumerate(short.bugs):
        alone = bug.options.index(bug.answer) + 1
        assert rows[0, turn]["tries"] == alone
        for size in (1, 3, 10):
            r = rows[size, turn]
            who = sees(size, bug.agent)
            assert r["notes"] == sum(b.agent in who for b in short.bugs[:turn])
            alike = [b for b in short.bugs[:turn] if b.agent in who and b.area == bug.area]
            if not alike:
                assert r["tries"] == alone
            helped += r["tries"] < alone and r["met_teammate"]
    assert helped
    hosting.main([*arguments, "--yes"], FAKE)
    assert "would start 0" in capsys.readouterr().out
