"""Unit tests for phase0.similarity (written before the implementation)."""

import math

import numpy as np
import pytest

from phase0.similarity import (
    cosine_similarity,
    cosine_similarity_matrix,
    cosine_similarity_python,
    jaccard_similarity,
)

BOTH_IMPLEMENTATIONS = pytest.mark.parametrize(
    "cosine", [cosine_similarity_python, cosine_similarity], ids=["python", "numpy"]
)


# --- Cosine similarity: geometric properties ---------------------------------


@pytest.mark.unit
@BOTH_IMPLEMENTATIONS
def test_identical_vectors_have_similarity_one(cosine) -> None:
    assert cosine([1.0, 2.0, 3.0], [1.0, 2.0, 3.0]) == pytest.approx(1.0)


@pytest.mark.unit
@BOTH_IMPLEMENTATIONS
def test_opposite_vectors_have_similarity_minus_one(cosine) -> None:
    assert cosine([1.0, 2.0, 3.0], [-1.0, -2.0, -3.0]) == pytest.approx(-1.0)


@pytest.mark.unit
@BOTH_IMPLEMENTATIONS
def test_orthogonal_vectors_have_similarity_zero(cosine) -> None:
    assert cosine([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)


@pytest.mark.unit
@BOTH_IMPLEMENTATIONS
def test_matches_hand_calculated_example(cosine) -> None:
    # Worked example from the notes: 32 / (sqrt(14) * sqrt(77))
    expected = 32 / (math.sqrt(14) * math.sqrt(77))

    assert cosine([1, 2, 3], [4, 5, 6]) == pytest.approx(expected)
    assert expected == pytest.approx(0.9746, abs=1e-4)


@pytest.mark.unit
@BOTH_IMPLEMENTATIONS
def test_is_invariant_to_vector_length(cosine) -> None:
    # Cosine measures direction only: scaling a vector changes nothing.
    assert cosine([1, 2, 3], [5, 10, 15]) == pytest.approx(1.0)


@pytest.mark.unit
@BOTH_IMPLEMENTATIONS
def test_is_symmetric(cosine) -> None:
    a, b = [0.3, -1.2, 4.0], [2.0, 0.5, -0.7]

    assert cosine(a, b) == pytest.approx(cosine(b, a))


@pytest.mark.unit
def test_python_and_numpy_versions_agree_on_random_vectors() -> None:
    rng = np.random.default_rng(seed=42)  # seeded: the test is deterministic
    for _ in range(20):
        a, b = rng.normal(size=768), rng.normal(size=768)

        assert cosine_similarity_python(list(a), list(b)) == pytest.approx(
            cosine_similarity(a, b)
        )


# --- Cosine similarity: invalid input ----------------------------------------


@pytest.mark.unit
@BOTH_IMPLEMENTATIONS
def test_zero_vector_raises(cosine) -> None:
    # The angle to a zero vector is undefined (division by zero).
    with pytest.raises(ValueError, match="zero"):
        cosine([0.0, 0.0], [1.0, 2.0])


@pytest.mark.unit
@BOTH_IMPLEMENTATIONS
def test_mismatched_dimensions_raise(cosine) -> None:
    with pytest.raises(ValueError, match="dimension"):
        cosine([1.0, 2.0], [1.0, 2.0, 3.0])


@pytest.mark.unit
@BOTH_IMPLEMENTATIONS
def test_empty_vectors_raise(cosine) -> None:
    with pytest.raises(ValueError, match="empty"):
        cosine([], [])


# --- Similarity matrix -------------------------------------------------------


@pytest.mark.unit
def test_matrix_matches_pairwise_function() -> None:
    vectors = np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0], [-1.0, 0.0, 2.0]])

    matrix = cosine_similarity_matrix(vectors)

    assert matrix.shape == (3, 3)
    for i in range(3):
        for j in range(3):
            assert matrix[i, j] == pytest.approx(
                cosine_similarity(vectors[i], vectors[j])
            )


@pytest.mark.unit
def test_matrix_is_symmetric_with_unit_diagonal() -> None:
    vectors = np.random.default_rng(seed=7).normal(size=(5, 16))

    matrix = cosine_similarity_matrix(vectors)

    np.testing.assert_allclose(matrix, matrix.T)
    np.testing.assert_allclose(np.diag(matrix), np.ones(5))


@pytest.mark.unit
def test_matrix_rejects_zero_rows() -> None:
    with pytest.raises(ValueError, match="zero"):
        cosine_similarity_matrix(np.array([[1.0, 0.0], [0.0, 0.0]]))


# --- Jaccard (lexical baseline) ----------------------------------------------


@pytest.mark.unit
def test_jaccard_identical_texts_is_one() -> None:
    assert jaccard_similarity("hostel fee", "hostel fee") == 1.0


@pytest.mark.unit
def test_jaccard_disjoint_texts_is_zero() -> None:
    assert jaccard_similarity("hostel curfew", "library books") == 0.0


@pytest.mark.unit
def test_jaccard_known_value() -> None:
    # shared {hostel, fee} / all {hostel, fee, due, paid} = 2/4
    assert jaccard_similarity("hostel fee due", "hostel fee paid") == 0.5


@pytest.mark.unit
def test_jaccard_ignores_case_and_punctuation() -> None:
    assert jaccard_similarity("Hostel FEE?", "hostel, fee.") == 1.0


@pytest.mark.unit
def test_jaccard_of_empty_texts_is_zero() -> None:
    assert jaccard_similarity("", "...") == 0.0
