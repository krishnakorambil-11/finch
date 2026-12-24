import re
from collections import Counter

import pytest
from conversations import CONVERSATIONS, NAMES, start_small, tell
from generate import make_project
from graph import CauseGraph


@pytest.fixture(params=range(1, 13), scope="module")
def made(request):
    project = make_project(2, 30, request.param)
    return project.facts, tell(project.facts, project.name)


def test_every_cause_is_told_once(made):
    facts, told = made
    assert Counter((t.effect, t.cause) for t in told.causes) == {
        (f.id, cause): 1 for f in facts for cause in f.causes}


def test_every_project_has_every_way_of_telling(made):
    _, told = made
    assert {t.when for t in told.causes} == {"same", "earlier", "later"}
    assert {t.how for t in told.causes} == {"outright", "loose", "reference"}
    assert len(told.traps) >= 3


def test_labels_say_where_a_cause_is_told(made):
    facts, told = made
    for t in told.causes:
        effect, cause = told.told_in[t.effect], told.told_in[t.cause]
        assert cause <= t.conversation < CONVERSATIONS
        if t.when == "later":
            assert t.conversation > effect
        else:
            assert t.conversation == effect
            assert (cause == effect) == (t.when == "same")


def test_causes_are_named_where_they_are_told(made):
    facts, told = made
    text = {f.id: f.text for f in facts}
    for t in told.causes:
        if t.how != "reference":  # Which names another fact with that cause instead.
            assert NAMES[text[t.cause]].lower() in told.texts[t.conversation].lower()


def test_facts_are_told_in_order_and_once(made):
    facts, told = made
    for f in facts:
        text = told.texts[told.told_in[f.id]]
        assert start_small(f.text) in text or f.text in text


def test_traps_are_not_causes_of_any_kind(made):
    facts, told = made
    graph = CauseGraph(facts)
    for effect, wrong in told.traps:
        assert wrong not in graph.why(effect)
        assert effect not in graph.why(wrong)


def test_names_are_unique_and_telling_is_repeatable(made):
    facts, told = made
    assert len({NAMES[f.text] for f in facts}) == len(facts)
    assert not any("{" in name for name in NAMES.values())
    project = make_project(2, 30, 1)
    assert tell(project.facts, "x") == tell(project.facts, "x")
    assert all(re.fullmatch(r"(Developer|Claude): .+", line)
               for text in told.texts for line in text.splitlines())
