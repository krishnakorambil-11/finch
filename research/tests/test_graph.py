import random

import pytest
from graph import CauseGraph, Fact


def test_one_surviving_cause_is_enough():
    graph = CauseGraph([Fact("a", ""), Fact("b", "", retired=True), Fact("c", "", ("a", "b"))])
    assert graph.orphans() == set()
    assert graph.loses("a") == {"c"}


def test_losing_a_reason_cascades():
    graph = CauseGraph([Fact("a", "", retired=True), Fact("b", "", ("a",)), Fact("c", "", ("b",))])
    assert graph.orphans() == {"b", "c"}
    assert graph.why("c") == {"b": 1, "a": 2}
    assert graph.downstream("a") == {"b": 1, "c": 2}


def test_two_causes_with_the_same_root_fall_together():
    graph = CauseGraph([Fact("root", ""), Fact("left", "", ("root",)),
                        Fact("right", "", ("root",)), Fact("end", "", ("left", "right"))])
    assert graph.loses("left") == set()
    assert graph.loses("root") == {"left", "right", "end"}


def test_a_fact_without_causes_is_not_an_orphan():
    assert CauseGraph([Fact("a", "")]).orphans() == set()


def test_cycles_and_unknown_causes_are_refused():
    with pytest.raises(ValueError, match="its own causes"):
        CauseGraph([Fact("a", "", ("b",)), Fact("b", "", ("a",))])
    with pytest.raises(ValueError, match="unknown cause"):
        CauseGraph([Fact("a", "", ("b",))])


def reached_from_live_roots(facts, without=None):
    """`supported`, worked out the other way: forwards from the roots."""
    live = [f for f in facts if not f.retired and f.id != without]
    reached = {f.id for f in live if not f.causes}
    while True:
        more = {f.id for f in live if reached & set(f.causes)} - reached
        if not more:
            return reached
        reached |= more


def test_random_graphs_agree_with_a_second_method():
    rng = random.Random(1)
    for _ in range(300):
        facts = []
        for n in range(rng.randint(1, 25)):
            causes = rng.sample(range(n), min(n, rng.choice([0, 1, 1, 2, 3])))
            facts.append(Fact(str(n), "", tuple(map(str, causes)), rng.random() < 0.15))
        graph = CauseGraph(facts)
        before = reached_from_live_roots(facts)
        assert graph.orphans() == {f.id for f in facts if not f.retired} - before
        for fact in facts:
            after = reached_from_live_roots(facts, without=fact.id)
            assert graph.loses(fact.id) == before - after - {fact.id}
