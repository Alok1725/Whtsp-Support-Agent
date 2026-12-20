"""Similarity measures, implemented by hand.

cosine_similarity_python spells out the formula with plain loops so that every
step is visible. cosine_similarity does the same with NumPy (vectorized,
fast); a unit test checks that both agree. jaccard_similarity is a lexical
(word-overlap) baseline to contrast with semantic similarity.

    cos(theta) = (a . b) / (||a|| * ||b||)
"""

import math
import re
from collections.abc import Sequence

import numpy as np
from numpy.typing import ArrayLike

_WORD_PATTERN = re.compile(r"\w+(?:-\w+)*")  # keeps codes like "CS-301" whole


def _validate_pair_lengths(length_a: int, length_b: int) -> None:
    if length_a == 0 or length_b == 0:
        raise ValueError("Cannot compare empty vectors.")
    if length_a != length_b:
        raise ValueError(f"Vector dimensions differ: {length_a} vs {length_b}.")


def cosine_similarity_python(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine similarity with explicit loops (teaching version, O(n))."""
    _validate_pair_lengths(len(a), len(b))

    dot_product = 0.0
    sum_squares_a = 0.0
    sum_squares_b = 0.0
    for value_a, value_b in zip(a, b):
        dot_product += value_a * value_b
        sum_squares_a += value_a * value_a
        sum_squares_b += value_b * value_b

    norm_a, norm_b = math.sqrt(sum_squares_a), math.sqrt(sum_squares_b)
    if norm_a == 0.0 or norm_b == 0.0:
        raise ValueError("Cosine similarity is undefined for a zero vector.")
    return dot_product / (norm_a * norm_b)


def cosine_similarity(a: ArrayLike, b: ArrayLike) -> float:
    """Cosine similarity of two 1-D vectors using NumPy."""
    vector_a = np.asarray(a, dtype=np.float64)
    vector_b = np.asarray(b, dtype=np.float64)
    _validate_pair_lengths(vector_a.size, vector_b.size)

    norm_a, norm_b = np.linalg.norm(vector_a), np.linalg.norm(vector_b)
    if norm_a == 0.0 or norm_b == 0.0:
        raise ValueError("Cosine similarity is undefined for a zero vector.")
    return float(np.dot(vector_a, vector_b) / (norm_a * norm_b))


def cosine_similarity_matrix(vectors: ArrayLike) -> np.ndarray:
    """All-pairs cosine similarity for the rows of an (n, d) matrix.

    Normalize every row to unit length once; then a single matrix product
    gives every pairwise dot product, which for unit vectors equals cosine.
    This is the same trick vector databases rely on.
    """
    matrix = np.asarray(vectors, dtype=np.float64)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    if np.any(norms == 0.0):
        raise ValueError("Cosine similarity is undefined for a zero vector.")
    unit_rows = matrix / norms
    return unit_rows @ unit_rows.T


def jaccard_similarity(text_a: str, text_b: str) -> float:
    """Word-overlap similarity: |shared words| / |all distinct words|.

    Case-insensitive; punctuation is ignored. Returns 0.0 if both are empty.
    """
    words_a = set(_WORD_PATTERN.findall(text_a.lower()))
    words_b = set(_WORD_PATTERN.findall(text_b.lower()))
    all_words = words_a | words_b
    if not all_words:
        return 0.0
    return len(words_a & words_b) / len(all_words)
