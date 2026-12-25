"""RAG steps 3-4: build a vector index and retrieve the top-K chunks.

Dense retrieval with exact (brute-force) cosine search: the query is compared
with every chunk. Phase 1 moves the same idea into PostgreSQL with pgvector.
"""

from dataclasses import dataclass
from typing import Any

import numpy as np

from phase0.chunking import Chunk
from phase0.embeddings import EmbeddingCache, embed_texts, format_document, format_query


@dataclass(frozen=True)
class VectorIndex:
    """Chunks and their vectors: row i of `vectors` belongs to `chunks[i]`.

    The model and dimensions are stored so that queries are always embedded
    the same way as the chunks; vectors from different models can't be compared.
    """

    chunks: list[Chunk]
    vectors: np.ndarray
    model: str
    dimensions: int

    def __post_init__(self) -> None:
        if len(self.chunks) != len(self.vectors):
            raise ValueError(
                f"Index mismatch: {len(self.chunks)} chunks, {len(self.vectors)} vectors."
            )


@dataclass(frozen=True)
class RetrievedChunk:
    """One search result. `rank` starts at 1 (best)."""

    chunk: Chunk
    score: float
    rank: int


def build_index(
    client: Any, chunks: list[Chunk], *, model: str, dimensions: int, cache: EmbeddingCache
) -> VectorIndex:
    """Embed every chunk in the retrieval *document* format."""
    vectors = embed_texts(
        client,
        [format_document(chunk.text, title=chunk.title) for chunk in chunks],
        model=model,
        dimensions=dimensions,
        cache=cache,
    )
    return VectorIndex(chunks, vectors, model=model, dimensions=dimensions)


def rank_chunks(query_vector: np.ndarray, index: VectorIndex, *, k: int) -> list[RetrievedChunk]:
    """Return the k chunks with the highest cosine similarity, best first.

    Always returns results, even if nothing is relevant: ranking has no
    built-in notion of "not found".
    """
    if k <= 0:
        raise ValueError("k must be a positive integer.")
    norms = np.linalg.norm(index.vectors, axis=1) * np.linalg.norm(query_vector)
    scores = (index.vectors @ query_vector) / norms  # one cosine per chunk
    # Negate to sort descending; "stable" keeps document order for ties.
    best = np.argsort(-scores, kind="stable")[:k]
    return [
        RetrievedChunk(index.chunks[i], float(scores[i]), rank)
        for rank, i in enumerate(best, start=1)
    ]


def retrieve(
    client: Any, question: str, index: VectorIndex, *, k: int, cache: EmbeddingCache
) -> list[RetrievedChunk]:
    """Embed the question in the *query* format and rank all chunks."""
    query_vector = embed_texts(
        client,
        [format_query(question)],
        model=index.model,
        dimensions=index.dimensions,
        cache=cache,
    )[0]
    return rank_chunks(query_vector, index, k=k)
