"""Reciprocal Rank Fusion, with numbers that can be checked by hand."""

import pytest

from app.rag.fusion import fuse
from app.rag.retrieval import Passage

pytestmark = pytest.mark.unit


def ranking(names: str, score: float = 0.5) -> list[Passage]:
    return [Passage(name, name.upper(), 0, f"text {name}", score) for name in names]


def names(passages: list[Passage]) -> str:
    return "".join(passage.source_key for passage in passages)


def test_the_score_adds_one_over_constant_plus_place() -> None:
    fused = fuse([ranking("ab"), ranking("bc")], constant=60, limit=10)
    assert names(fused) == "bac"
    assert [p.score for p in fused] == pytest.approx([1 / 62 + 1 / 61, 1 / 61, 1 / 62])


def test_twice_in_the_middle_beats_once_at_the_top() -> None:
    # 1/64 + 1/62 = 0.0318 against 1/61 = 0.0164.
    assert names(fuse([ranking("axyb"), ranking("zb")], constant=60, limit=1)) == "b"


def test_a_small_constant_favours_the_top() -> None:
    # "a": first in one list. "b": tenth in both.
    long = [ranking("acdefghijb"), ranking("klmnopqrsb")]
    assert names(fuse(long, constant=60, limit=1)) == "b"
    assert names(fuse(long, constant=1, limit=1)) == "a"


def test_weights() -> None:
    lists = [ranking("a"), ranking("b")]
    assert names(fuse(lists, constant=60, weights=(1, 2), limit=2)) == "ba"
    assert fuse(lists, constant=60, weights=(1, 2), limit=1)[0].score == pytest.approx(2 / 61)


def test_the_original_scores_have_no_influence() -> None:
    assert names(fuse([ranking("a", 0.01), ranking("b", 99.0)], constant=60, limit=2)) == "ab"


def test_equal_scores_keep_the_first_list_first() -> None:
    assert names(fuse([ranking("ab"), ranking("cd")], constant=60, limit=4)) == "acbd"


def test_two_chunks_of_one_document_stay_apart() -> None:
    first, second = Passage("d", "D", 0, "x", 1), Passage("d", "D", 1, "y", 1)
    assert [p.text for p in fuse([[first, second], [second]], constant=60, limit=5)] == ["y", "x"]


def test_empty_lists() -> None:
    assert names(fuse([ranking("ab"), []], constant=60, limit=5)) == "ab"
    assert fuse([[], []], constant=60, limit=5) == []


def test_one_weight_per_list() -> None:
    with pytest.raises(ValueError):
        fuse([ranking("a"), ranking("b")], constant=60, weights=(1,), limit=5)
