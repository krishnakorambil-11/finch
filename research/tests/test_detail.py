import sys
from collections import Counter
from pathlib import Path

import detail
import pytest
import report_detail
from bugs import BUGS, DEALT
from report_detail import Point, Results
from run import read_results
from stories import DEALT as USED
from stories import KINDS, conversation, make_task, projects

FAKE = [sys.executable, str(Path(__file__).with_name("fake_detail.py"))]


def arguments(out):
    return ["--practice", "--yes", "--jobs", "6", "--out", str(out)]


def test_parts_are_dealt_from_what_was_written():
    assert USED is DEALT
    changed = 0
    for bug, dealt in zip(BUGS, DEALT, strict=True):
        assert {dealt.cause, *dealt.other_causes} == {bug.cause, *bug.other_causes}
        assert {dealt.fix, dealt.untried, *dealt.attempts} == {bug.fix, bug.untried, *bug.attempts}
        # The fix belongs to the true cause, so the story makes sense.
        fixes = dict(zip((bug.cause, *bug.other_causes), (bug.fix, *bug.attempts)))
        assert fixes[dealt.cause] == dealt.fix
        assert len({dealt.lifted, *dealt.not_lifted}) == 4
        changed += dealt.cause != bug.cause
    assert changed > len(BUGS) / 2


def test_a_conversation_says_every_detail_once():
    for bug in DEALT:
        text = conversation(bug)
        for detail_ in (bug.error, bug.cause, bug.fix, bug.option, bug.reason, *bug.attempts):
            assert text.count(detail_) == 1, detail_
        # What is still untried must be worked out, and the change that would
        # allow the option hasn't happened.
        assert bug.untried not in text and bug.lifted not in text


def test_projects():
    real, practice = projects(), projects(practice=True)[0]
    assert len(real) == 6
    asked = Counter(b.part for p in [*real, practice] for b in p.bugs)
    assert len(asked) == 28 and set(asked.values()) == {1}
    for p in [*real, practice]:
        assert Counter(t.kind for t in p.tasks) == dict.fromkeys(KINDS, 2)
        inside = {b.part for b in (*p.bugs, *p.background)}
        assert len(inside) == 16
        assert all((t.part in inside) == (t.kind != "new") for t in p.tasks)
    assert projects() == real


def test_the_right_letter_is_not_always_the_same():
    letters = Counter(make_task(b, kind).answer for b in DEALT for kind in KINDS[:4])
    assert set(letters) == set("ABCD") and max(letters.values()) < 45


@pytest.mark.parametrize("reply, answer", [
    ("Because of X.\n\nAnswer: B", "B"), ("**Answer: C**", "C"), ("Answer: **D**", "D"),
    ("Answer: A) wait\nAnswer: E", "E"), ("answer: (b)", "B"), ("I think B", None), ("Answer: Because", None)])
def test_reading_the_answer(reply, answer):
    assert detail.read_answer(reply) == answer


def test_nothing_starts_without_yes(tmp_path, capsys):
    detail.main(["--practice", "--out", str(tmp_path / "out")], command=["there is no such command"])
    assert "16 saving sessions and 70 task sessions" in capsys.readouterr().out
    assert not (tmp_path / "out").exists()


def test_each_level_settles_only_what_it_holds(tmp_path, monkeypatch, capsys):
    detail.main(arguments(tmp_path), command=FAKE)
    results = Results(tmp_path)
    assert len(results.rows) == 70
    settled = {"0": {"new"}, "1": {"new", "again"}, "2": {"new", "again", "cause"},
               "3": {"new", "again", "cause", "next"}, "4": set(KINDS), "5": set(KINDS), "perfect": set(KINDS)}
    for setup, kinds in settled.items():
        assert {k for k in KINDS if results.share(setup, k) == 1} == kinds, setup
        assert {results.share(setup, k) for k in set(KINDS) - kinds} <= {0}, setup
    # Requests of 100, 200 and 300 tokens, against one of 100. The 2 tasks in
    # 10 about unknown bugs find no record to read, so they stop at 200.
    assert results.point("5").using == pytest.approx(0.8 * (300 + 30 - 100) + 0.2 * (200 + 10 - 100))
    # Saving: 200 and a tenth of the first 100 again, 7 written, less the first 100.
    assert results.point("4").saving == pytest.approx(200 + 10 + 35 - 100)
    assert results.point("5").saving == results.point("perfect").saving == 0
    assert set(report_detail.leaks(tmp_path).values()) == {(0, 0)}
    monkeypatch.setattr(sys, "argv", ["", str(tmp_path)])
    report_detail.main()
    assert "Sweet spot: level 5" in capsys.readouterr().out

    detail.main(arguments(tmp_path), command=FAKE)
    assert len(read_results(tmp_path)) == 70


def test_a_saver_that_saves_nothing_helps_with_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE", "lazy")
    monkeypatch.setattr(detail, "SETUPS", ("0", "4"))
    detail.main(arguments(tmp_path), command=FAKE)
    assert {r["chosen"] for r in read_results(tmp_path)} == {"E"}


def test_a_failed_session_is_not_kept(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE", "fail")
    with pytest.raises(SystemExit, match="failed and weren't saved"):
        detail.main(arguments(tmp_path), command=FAKE)
    assert not list((tmp_path / "saved").iterdir()) and not read_results(tmp_path)


def test_the_sweet_spot_weighs_score_against_overhead():
    results = Results.__new__(Results)
    results.projects = ["a", "b"]
    points = {0: Point(0.2, 0, 0), 1: Point(0.4, 1000, 500), 2: Point(0.6, 1500, 1000),
              3: Point(0.65, 4000, 1500), 4: Point(0.6, 5000, 2000), 5: Point(0.66, 20_000, 0)}
    results.by_project = {(p, str(level)): point for p in "ab" for level, point in points.items()}
    assert results.best() == 2  # Level 3 adds 0.05, worth 1000, for 2700.
    assert results.best(worth=500) == 0
    assert results.best(worth=100_000) == 3
    assert results.best(uses=0.01) == 0  # Saving is wasted if nobody asks.
    assert results.certainty() == {0: 0, 1: 0, 2: 1, 3: 0, 4: 0, 5: 0}
    assert results.pick() == (2, [2])


def test_no_winner_is_named_when_the_projects_disagree():
    results = Results.__new__(Results)
    results.projects = ["a", "b"]
    results.by_project = {(p, str(level)): Point(0, 0, 0) for p in "ab" for level in range(6)}
    results.by_project |= {("a", "1"): Point(0.9, 1000, 0), ("b", "1"): Point(0.5, 1000, 0),
                           ("a", "3"): Point(0.5, 3000, 0), ("b", "3"): Point(1, 3000, 0)}
    assert results.best() == 3 or results.best() == 1
    assert results.pick() == (1, [1, 3])  # The cheaper one is preferred.
