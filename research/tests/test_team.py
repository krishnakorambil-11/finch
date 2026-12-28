"""The test of shared memory. None of this starts a real Claude session."""

import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

import pytest

import report_team
import team as runner
from desk import add_trying
from teams import (AGENTS, CAUSES, FAMILIES, PARTS, REPOS, ROUNDS, TRIES, background, make_team, output, task,
                   teams)

FAKE = [sys.executable, str(Path(__file__).with_name("fake_team.py"))]
EVERY = [make_team(name) for name in REPOS]


@pytest.mark.parametrize("team", EVERY, ids=REPOS)
def test_a_team_meets_the_planned_bugs(team):
    assert Counter(c.kind for c in team.cases) == {"common": 10, "pair": 4, "own": 4, "lookalike": 4, "new": 3}
    assert len({c.part for c in team.cases}) == 25
    for r in range(ROUNDS):
        assert {c.agent for c in team.cases[r * AGENTS:(r + 1) * AGENTS]} == set(range(AGENTS))
    for turn, case in enumerate(team.cases):
        met = [team.cases[n] for n in team.met_before(turn)]
        alike = [c for n, c in enumerate(team.cases) if n < turn and c.family == case.family]
        if case.kind == "common":
            assert len(met) == turn // AGENTS and len({c.agent for c in met} | {case.agent}) == len(met) + 1
        if case.kind == "pair" and met:
            assert met[0].agent != case.agent
        if case.kind == "own" and met:
            assert met[0].agent == case.agent
        if case.kind == "lookalike":
            assert not met and any(c.agent != case.agent for c in alike)
        if case.kind == "new":
            assert not met and not alike
        assert all(set(c.changes) == set(case.changes) for c in alike)
        # The error is never worded like the last one of its family.
        if alike:
            assert re.sub(r"\d+", "", alike[-1].error) != re.sub(r"\d+", "", case.error)
        if met:
            assert met[-1].family == case.family
    assert team == make_team(team.name)


def test_the_text_never_gives_the_answer_away():
    places = Counter()
    for team in EVERY:
        for case in team.cases:
            places[case.changes.index(case.answer)] += 1
            assert len(set(case.changes)) == 8
            assert CAUSES[case.cause][0] not in task(case)
            for change in case.changes:
                told = output(case, change)
                assert ("The bug is gone" in told) == (change == case.answer)
                assert (CAUSES[case.cause][0] in told) == (change == case.answer)
    assert max(places.values()) < 65  # Of 325, about 41 each.
    assert len(set(CAUSES)) == 30 and len(set(PARTS)) == 40 and len(FAMILIES) == 24
    assert len(teams()) == 12 and [t.name for t in teams(practice=True)] == [REPOS[-1]]
    assert REPOS[-1] not in {t.name for t in teams()}


def test_other_codebases_are_never_alike():
    for team in EVERY:
        met = {w.lower() for c in team.cases for e in FAMILIES[c.family][0] for w in [e.split(":")[0]]}
        records = background(team)
        assert len(records) == 100
        assert not any(m in r["error"].lower() for m in met for r in records)


class Server:
    """Keeps the tool, to call it directly."""

    def tool(self, name):
        return lambda function: setattr(self, "function", function)


def test_only_five_tries(tmp_path):
    case, server = EVERY[0].cases[0], Server()
    add_trying(server, case, tmp_path / "tries.json")
    wrong = [c for c in case.changes if c != case.answer]
    assert "Tries left: 4." in server.function(f"- {wrong[0].upper()}.")
    for bad in (wrong[0], "", "A"):  # Costs no try.
        with pytest.raises(Exception, match="tried already|one of the changes"):
            server.function(bad)
    for change in wrong[1:TRIES]:
        server.function(change)
    with pytest.raises(Exception, match="no tries left"):
        server.function(case.answer)
    assert json.loads((tmp_path / "tries.json").read_text()) == wrong[:TRIES]


def test_who_sees_what():
    records = [{"agent": a} for a in (0, 1, 2, 3, 4, 0)]
    assert runner.visible(records, "own", 0) == [0, 5]
    assert runner.visible(records, "pair", 4) == [0, 4, 5]
    assert runner.visible(records, "team", 2) == runner.visible(records, "everything", 2) == list(range(6))


def long_words(text):
    return {w.lower() for w in re.findall(r"[A-Za-z]{5,}", text)}


def row(team, setup, turn, solved, size, kind="common", met=0):
    return {"team": team, "setup": setup, "turn": turn, "kind": kind, "met_before": met, "answer": "A",
            "tried": ["A"] if solved else ["B"], "solved": solved, "sizes": [size], "output_tokens": 0}


def test_scoring_follows_the_plan():
    sizes = {"none": 9000, "own": 9000, "pair": 6000, "team": 4000, "everything": 5000, "perfect": 1000}
    results = report_team.Results([
        row(t, s, n, s != "none" or n < 3, size + 100 * k * n, met=n)
        for k, t in enumerate("abc") for s, size in sizes.items() for n in range(5)])
    assert results.best() == "team" and results.pick() == ("team", ["team"])  # Never perfect.
    assert results.average("none", report_team.solved) == pytest.approx(0.6)
    middle, half = results.difference("team", "own", report_team.work, report_team.met_by_other)
    assert (middle, half) == (-5000, 0)
    assert results.fifth_minus_first("team", report_team.work)[0] == pytest.approx(400)
    # When two setups do equally well, the one with less work is preferred.
    tied = report_team.Results([
        row(t, s, 0, True, {"team": 4000 + k * 100, "pair": 4150 - k * 100}.get(s, 30_000))
        for k, t in enumerate("abc") for s in sizes])
    chosen, running = tied.pick()
    assert set(running) == {"pair", "team"} and chosen == "pair"


@pytest.mark.skipif("FINCH_FOLDER" not in os.environ, reason="needs FINCH_FOLDER, with finch's server and engine")
def test_agents_learn_only_from_the_memory_they_have(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(sys, "path", sys.path[:])
    # A third of the team's turns, which is enough to see it.
    short = [make_team(REPOS[-1])]
    turns = 13
    monkeypatch.setattr(runner, "teams", lambda practice: [type(t)(t.name, t.cases[:turns]) for t in short])
    arguments = ["--finch", os.environ["FINCH_FOLDER"], "--out", str(tmp_path), "--practice"]
    runner.main(arguments, FAKE)
    assert "would start 78" in capsys.readouterr().out and not (tmp_path / "stores").exists()
    runner.main([*arguments, "--yes"], FAKE)

    found = 0
    rows = {(r["setup"], r["turn"]): r for r in runner.read_results(tmp_path)}
    assert len(rows) == 78
    for turn, case in enumerate(short[0].cases[:turns]):
        met = [short[0].cases[n] for n in short[0].met_before(turn)]
        # finch matches whole words, so a search only finds errors that share one.
        shared = [n for n in short[0].met_before(turn) if rows["team", n]["solved"]
                  and long_words(short[0].cases[n].error) & long_words(case.error)]
        found += bool(shared)
        if shared:
            assert rows["team", turn]["tried"] == rows["everything", turn]["tried"] == [case.answer]
        assert rows["perfect", turn]["handed"] == bool(met)
        if met and not any(c.agent == case.agent and c.family == case.family for c in short[0].cases[:turn]):
            assert rows["own", turn]["tried"] == rows["none", turn]["tried"]
    assert found
    for setup, count in (("none", 0), ("own", turns), ("team", turns), ("everything", turns)):
        assert len(runner.load(runner.store_path(tmp_path, short[0].name, setup, turns))) == count

    # Nothing is left to do, and other conditions are refused.
    runner.main([*arguments, "--yes"], FAKE)
    assert "would start 0" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="max_turns changed"):
        runner.main([*arguments, "--yes", "--max-turns", "9"], FAKE)


def test_the_best_setup_depends_on_how_common_repeats_are():
    # Sharing costs more, and pays only for bugs that somebody has met.
    results = report_team.Results([
        row(t, s, n, s == "team" and n == 1, 5000 if s == "team" else 1000, "common" if n else "new", n)
        for t in "ab" for s in runner.SETUPS for n in range(2)])
    assert results.best_for(0) == "none" and results.best_for(1) == "team"
    assert results.best_for(1, worth=3000) == "none"
