import json
import sys
from pathlib import Path

import generate
import pytest
import run
from report import report, size_of
from score import score

FAKE = [sys.executable, str(Path(__file__).with_name("fake_claude.py"))]


@pytest.fixture
def folders(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["generate.py", "--projects", "1", "--out", str(tmp_path / "in")])
    generate.main()
    return ["--projects", str(tmp_path / "in"), "--out", str(tmp_path / "out")], tmp_path / "out"


def test_nothing_starts_without_yes(folders, capsys):
    arguments, out = folders
    run.main(arguments, claude=["there is no such command"])
    assert "This would start 30," in capsys.readouterr().out
    assert not out.exists()


def test_a_run_can_be_continued_and_reported(folders, capsys):
    arguments, out = folders
    arguments += ["--yes", "--jobs", "3"]
    run.main([*arguments, "--limit", "3"], claude=FAKE)
    first = run.read_results(out)
    # The first three are one question, in each setup.
    assert {r["setup"] for r in first} == {"none", "text", "graph"}
    assert len({(r["project"], r["number"]) for r in first}) == 1
    run.main([*arguments, "--limit", "6"], claude=FAKE)

    rows = run.read_results(out)
    assert rows[:3] == first
    assert len({(r["project"], r["number"], r["setup"]) for r in rows}) == len(rows) == 9
    for row in rows:
        assert (row["input_tokens"], row["output_tokens"], row["seconds"]) == (123, 7, 1.5)
        if row["setup"] != "none" and row["kind"] != "lookup":
            assert score(row["answer"], row["reply"]).exact
            assert row["tool_calls"]
    assert {size_of(r) for r in rows} == {30}
    text = report(rows)
    assert "graph minus text, all questions: +0.00 F1 over 3" in text

    with pytest.raises(SystemExit, match="model changed"):
        run.main([*arguments, "--model", "another"], claude=FAKE)


def test_failed_sessions_are_not_saved_and_stop_the_run(folders, monkeypatch, capsys):
    arguments, out = folders
    monkeypatch.setenv("FAKE_CLAUDE", "fail")
    with pytest.raises(SystemExit, match="3 failed"):
        run.main([*arguments, "--yes", "--jobs", "1"], claude=FAKE)
    assert "not signed in" in capsys.readouterr().out
    assert run.read_results(out) == []


def test_hanging_sessions_are_stopped(folders, monkeypatch, capsys):
    arguments, out = folders
    monkeypatch.setenv("FAKE_CLAUDE", "hang")
    with pytest.raises(SystemExit, match="1 failed"):
        run.main([*arguments, "--yes", "--limit", "1", "--timeout", "3"], claude=FAKE)
    assert "no answer after 3 seconds" in capsys.readouterr().out


def test_other_tools_stop_the_run(folders, monkeypatch):
    arguments, out = folders
    monkeypatch.setenv("FAKE_CLAUDE", "tools")
    with pytest.raises(SystemExit, match="Bash"):
        run.main([*arguments, "--yes", "--jobs", "1"], claude=FAKE)
    assert run.read_results(out) == []


def test_running_out_of_turns_counts_as_no_answer(folders, monkeypatch):
    arguments, out = folders
    monkeypatch.setenv("FAKE_CLAUDE", "turns")
    run.main([*arguments, "--yes", "--limit", "1"], claude=FAKE)
    [row] = run.read_results(out)
    assert row["out_of_turns"]
    assert not score(row["answer"], row["reply"]).answered


def test_every_question_runs_in_every_setup(folders):
    projects = sorted(Path(folders[0][1]).glob("*.json"))
    sessions = run.plan(projects, ["none", "text", "graph"])
    assert len({s.key for s in sessions}) == len(sessions) == 30
    assert sessions == run.plan(projects, ["none", "text", "graph"])
