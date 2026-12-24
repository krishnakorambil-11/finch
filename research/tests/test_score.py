import pytest
from score import score

A, B, C = "00000001", "00000002", "00000003"


def test_partly_right():
    # One of two found, and one invented.
    result = score([A, B], f'{{"ids": ["{A}", "{C}"]}}')
    assert result.f1 == pytest.approx(0.5)
    assert not result.exact
    assert result.answered


def test_order_repeats_and_short_ids_do_not_matter():
    assert score([A, B], '{"ids": [2, "1", "00000001"]}').exact


def test_no_ids_is_an_answer_but_silence_is_not():
    assert score([], 'Not recorded. {"ids": []}').f1 == 1
    assert score([], f'{{"ids": ["{A}"]}}').f1 == 0
    silent = score([], "Not recorded.")
    assert silent.f1 == 0
    assert not silent.answered


def test_the_last_answer_counts():
    assert score([B], f'{{"ids": ["{A}"]}} No, wait:\n```json\n{{"ids": ["{B}"]}}\n```').exact


@pytest.mark.parametrize("reply", [
    "", "{", '{"ids": "00000001"}', '{"ids": null}', '{"safe": true}', '{"ids": [1,]}'])
def test_unreadable_answers_score_zero(reply):
    assert score([A], reply).f1 == 0
    assert not score([A], reply).answered


def test_yes_or_no():
    assert score(True, '{"safe": true}').f1 == 1
    assert score(True, '{"safe": false}').f1 == 0
    assert score(False, '{"safe": false}').f1 == 1
    assert not score(False, '{"safe": "false"}').answered
