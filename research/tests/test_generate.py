import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import generate
import pytest
from generate import make_project
from graph import CauseGraph
from score import score

PROJECTS = [(30, n) for n in range(1, 21)] + [(299, 1), (300, 1), (300, 2)]


@pytest.fixture(params=PROJECTS, ids=str, scope="module")
def project(request):
    size, number = request.param
    return make_project(1, size, number)


def test_facts_can_be_saved_in_order(project):
    for number, fact in enumerate(project.facts, 1):
        assert fact.id == f"{number:08d}"
        assert all(cause < fact.id for cause in fact.causes)


def test_texts_are_unique(project):
    # A question names its fact by its text.
    assert len({fact.text for fact in project.facts}) == len(project.facts)


def test_every_project_has_the_same_mix_of_questions(project):
    assert Counter(q.kind for q in project.questions) == {
        "why": 2, "loses": 2, "orphans": 1, "safe": 2, "lookup": 2, "unrecorded": 1}
    assert {q.answer for q in project.questions if q.kind == "safe"} == {True, False}
    texts = [q.text for q in project.questions]
    assert len(set(texts)) == len(texts)


def test_answers_match_the_facts(project):
    graph = CauseGraph(project.facts)
    by_text = {fact.text: fact.id for fact in project.facts}
    for q in project.questions:
        if q.kind == "orphans":
            assert set(q.answer) == graph.orphans()
            continue
        if q.kind == "lookup":
            assert len(q.answer) == 1
            continue
        id = by_text[q.text.split('"')[1]]
        if q.kind in ("why", "unrecorded"):
            assert set(q.answer) == set(graph.why(id))
            assert q.depth == max(graph.why(id).values(), default=None)
        elif q.kind == "loses":
            assert set(q.answer) == graph.loses(id)
            assert q.depth == max(graph.downstream(id)[i] for i in q.answer)
        else:
            assert q.answer == (not graph.loses(id))


def test_right_answers_score_one_and_missing_ones_zero(project):
    for q in project.questions:
        key = "safe" if q.kind == "safe" else "ids"
        assert score(q.answer, json.dumps({key: q.answer})).f1 == 1
        assert score(q.answer, "").f1 == 0


def test_every_depth_is_asked():
    asked = {(q.kind, q.depth) for n in (1, 2) for q in make_project(1, 30, n).questions
             if q.depth}
    assert asked == {(kind, depth) for kind in ("why", "loses") for depth in (1, 2, 3, 4)}


def test_a_seed_always_gives_the_same_files(tmp_path):
    # In separate processes, as Python orders sets of strings differently in each.
    runs = []
    for name in ("one", "two"):
        subprocess.run([sys.executable, generate.__file__, "--projects", "2", "--seed", "7",
                        "--out", str(tmp_path / name)], check=True, capture_output=True)
        runs.append([p.read_bytes() for p in sorted(Path(tmp_path / name).iterdir())])
    assert len(runs[0]) == 2
    assert runs[0] == runs[1]
    assert make_project(1, 30, 1) != make_project(2, 30, 1)


def test_bad_sizes_are_refused():
    with pytest.raises(ValueError):
        make_project(1, 29, 1)
    with pytest.raises(ValueError):
        make_project(1, 301, 1)
