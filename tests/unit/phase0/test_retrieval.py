"""Unit tests for phase0.retrieval, using a fake embedding client."""

from types import SimpleNamespace

import numpy as np
import pytest

from phase0.chunking import Chunk
from phase0.embeddings import EmbeddingCache
from phase0.retrieval import VectorIndex, build_index, rank_chunks, retrieve

CHUNKS = [Chunk(f"d#{i}", "d", "Title", f"text {i}") for i in range(3)]
VECTORS = np.array([[1.0, 0.0], [0.0, 1.0], [1.0, 1.0]])
INDEX = VectorIndex(CHUNKS, VECTORS, model="m", dimensions=2)


class FakeClient:
    """Returns the same vector for every text and records what was sent."""

    def __init__(self, vector: list[float]) -> None:
        self.sent: list[str] = []
        self.requested: list[tuple[str, int]] = []
        self._vector = vector
        self.models = SimpleNamespace(embed_content=self._embed)

    def _embed(self, *, model, contents, config):
        self.sent += [c.parts[0].text for c in contents]
        self.requested.append((model, config.output_dimensionality))
        return SimpleNamespace(
            embeddings=[SimpleNamespace(values=self._vector) for _ in contents]
        )


@pytest.mark.unit
def test_ranks_by_cosine_best_first() -> None:
    results = rank_chunks(np.array([1.0, 0.1]), INDEX, k=3)

    assert [r.chunk.chunk_id for r in results] == ["d#0", "d#2", "d#1"]
    assert [r.rank for r in results] == [1, 2, 3]
    assert results[0].score > results[1].score > results[2].score


@pytest.mark.unit
def test_scores_are_true_cosines_even_for_unnormalized_vectors() -> None:
    index = VectorIndex(CHUNKS[:1], np.array([[5.0, 0.0]]), model="m", dimensions=2)

    assert rank_chunks(np.array([3.0, 0.0]), index, k=1)[0].score == pytest.approx(1.0)


@pytest.mark.unit
def test_k_limits_results_and_may_exceed_index_size() -> None:
    query = np.array([1.0, 0.0])

    assert len(rank_chunks(query, INDEX, k=2)) == 2
    assert len(rank_chunks(query, INDEX, k=99)) == 3


@pytest.mark.unit
def test_invalid_k_raises() -> None:
    with pytest.raises(ValueError, match="k"):
        rank_chunks(np.array([1.0, 0.0]), INDEX, k=0)


@pytest.mark.unit
def test_ties_keep_document_order() -> None:
    index = VectorIndex(CHUNKS, np.ones((3, 2)), model="m", dimensions=2)

    results = rank_chunks(np.array([1.0, 1.0]), index, k=3)

    assert [r.chunk.chunk_id for r in results] == ["d#0", "d#1", "d#2"]


@pytest.mark.unit
def test_index_rejects_mismatched_chunks_and_vectors() -> None:
    # A shifted index would return the wrong text for every match.
    with pytest.raises(ValueError, match="3 chunks"):
        VectorIndex(CHUNKS, VECTORS[:2], model="m", dimensions=2)


@pytest.mark.unit
def test_build_index_embeds_chunks_in_document_format(tmp_path) -> None:
    client = FakeClient([1.0, 0.0])

    index = build_index(
        client, CHUNKS, model="m", dimensions=2, cache=EmbeddingCache(tmp_path / "c")
    )

    assert client.sent[0] == "title: Title | text: text 0"
    assert index.vectors.shape == (3, 2)


@pytest.mark.unit
def test_retrieve_embeds_query_with_the_index_model_and_query_format(tmp_path) -> None:
    client = FakeClient([0.0, 1.0])

    results = retrieve(
        client, "When?", INDEX, k=1, cache=EmbeddingCache(tmp_path / "c")
    )

    assert client.sent == ["task: search result | query: When?"]
    assert client.requested == [("m", 2)]  # taken from the index, not a constant
    assert results[0].chunk.chunk_id == "d#1"
