import sys
from pathlib import Path

import generate
import pytest
import record
import report_recording
from run import read_results

FAKE = [sys.executable, str(Path(__file__).with_name("fake_claude.py"))]


@pytest.fixture
def folders(tmp_path, monkeypatch):
    projects, out = tmp_path / "in", tmp_path / "out"
    monkeypatch.setattr(sys, "argv", ["generate.py", "--projects", "1", "--seed", "2",
                                      "--out", str(projects)])
    generate.main()
    monkeypatch.setenv("FAKE_PROJECT", str(next(projects.glob("*.json"))))
    return projects, out


def arguments(projects, out):
    return ["--projects", str(projects), "--out", str(out), "--yes", "--jobs", "6"]


def test_nothing_starts_without_yes(folders, capsys):
    projects, out = folders
    record.main(arguments(projects, out)[:4], command=["there is no such command"])
    assert "12 recording sessions and 30 question sessions" in capsys.readouterr().out
    assert not out.exists()


def test_a_perfect_recorder_scores_one(folders, monkeypatch, capsys):
    projects, out = folders
    monkeypatch.setattr(sys, "argv", ["", str(projects), str(out)])
    record.main(arguments(projects, out), command=FAKE)
    recorded, answers = report_recording.analyse(projects, out)
    assert len(read_results(out)) == len(answers) == 30
    for (_, kind), r in recorded.items():
        assert r.facts_found == r.facts_true == 30
        assert not r.facts_twice and not r.invented and not r.retired_wrongly
        assert r.retired_found == r.retired_true
        if kind == "links":
            assert all(found for _, _, found in r.causes)
            assert r.recorded_causes == len(r.causes)
    for row, result in answers:
        if row["setup"] != "words" and row["kind"] != "lookup":
            assert result.exact, row
    report_recording.main()
    assert "traps recorded 0" in capsys.readouterr().out

    # Running it again has nothing left to do.
    record.main(arguments(projects, out), command=FAKE)
    assert len(read_results(out)) == 30


def test_a_recorder_that_records_nothing_scores_zero(folders, monkeypatch):
    projects, out = folders
    monkeypatch.setenv("FAKE_CLAUDE", "lazy")
    monkeypatch.setattr(record, "SETUPS", ("links",))
    record.main(arguments(projects, out), command=FAKE)
    recorded, answers = report_recording.analyse(projects, out)
    for r in recorded.values():
        assert r.facts_found == r.recorded_causes == 0
        assert not any(found for _, _, found in r.causes)
    assert all(result.f1 == 0 for row, result in answers if row["answer"] != [])


def test_a_broken_recording_is_not_kept(folders, monkeypatch):
    projects, out = folders
    monkeypatch.setenv("FAKE_CLAUDE", "fail")
    with pytest.raises(SystemExit, match="failed and weren't saved"):
        record.main(arguments(projects, out), command=FAKE)
    assert [p.name for p in (out / "stores").iterdir()] == ["s2-n30-001-perfect.json"]
    assert read_results(out) == []
