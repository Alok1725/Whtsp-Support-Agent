"""The retrieval metrics, with examples small enough to check by hand."""

import pytest

from evaluation.metrics import Result, evidence_ranks, mean

pytestmark = pytest.mark.unit


def test_the_rank_of_each_piece_of_evidence_is_found() -> None:
    texts = [("a", "nothing"), ("b", "The fee\n is Rs. 5."), ("a", "Gates close at 10 PM."), ("b", "The fee is Rs. 5.")]
    evidence = [("a", "gates close"), ("b", "fee is Rs. 5"), ("b", "missing")]
    assert evidence_ranks(texts, evidence) == [3, 2, None]  # The first place counts; line breaks and case don't.


def test_the_same_words_in_another_document_do_not_count() -> None:
    assert evidence_ranks([("other", "The fee is Rs. 5.")], [("fees", "The fee is Rs. 5.")]) == [None]


@pytest.mark.parametrize(
    ("ranks", "hit", "recall", "reciprocal"),
    [
        ([1], 1, 1, 1),
        ([2], 1, 1, 0.5),
        ([4], 0, 0, 0.25),
        ([None], 0, 0, 0),
        ([3, 1], 1, 1, 1),
        ([5, 2], 1, 0.5, 0.5),  # One of two.
        ([None, 4], 0, 0, 0.25),
    ],
)
def test_metrics_of_one_question(ranks, hit, recall, reciprocal) -> None:
    result = Result(ranks)
    assert (result.hit(3), result.recall(3), result.reciprocal_rank()) == (hit, recall, reciprocal)


def test_a_question_without_evidence_has_no_score() -> None:
    with pytest.raises(ValueError):
        Result([])


def test_the_mean() -> None:
    assert mean([1, 0, 0.5, 0.5]) == 0.5
