"""Score an agent's reply against the known answer, without a model as judge."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Score:
    f1: float  # The main score. For yes or no, 1 or 0.
    exact: bool
    answered: bool  # False if the reply had no answer we could read.


NO_ANSWER = Score(0.0, False, False)


def read_answer(reply: str, key: str) -> object | None:
    """The value of `key` in the last JSON object in the reply that has it."""
    for text in reversed(re.findall(r"\{[^{}]*\}", reply)):
        try:
            value = json.loads(text)
        except json.JSONDecodeError:
            continue
        if key in value:
            return value[key]
    return None


def clean_id(id: object) -> str:
    """The id as finch writes it: 12 and "12" both mean "00000012"."""
    text = str(id).strip()
    return text.zfill(8) if text.isdecimal() else text


def score(answer: list[str] | bool, reply: str) -> Score:
    """`answer` is the right one: ids in any order, or yes or no."""
    if isinstance(answer, bool):
        given = read_answer(reply, "safe")
        if not isinstance(given, bool):
            return NO_ANSWER
        return Score(float(given == answer), given == answer, True)

    given = read_answer(reply, "ids")
    if not isinstance(given, list):
        return NO_ANSWER
    right, got = set(answer), {clean_id(id) for id in given}
    if not right:
        return Score(float(not got), not got, True)
    return Score(2 * len(right & got) / (len(right) + len(got)), right == got, True)
