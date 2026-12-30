"""Hybrid retrieval: vector and full-text search, fused by Reciprocal Rank Fusion.

Their scores are on different scales, so only the places count.

The bot searches like this since 4.3 (ADR-021), except for follow-ups; see `Retriever`.
`python -m evaluation.retrieval --search hybrid` measures it.
"""

from collections.abc import Sequence
from dataclasses import replace

from sqlalchemy.ext.asyncio import AsyncSession

from app.rag.keywords import keyword_search
from app.rag.retrieval import Passage, search

DEPTH = 10  # Taken from each search. A chunk below that in both can't be found.
CONSTANT = 60  # The usual value. Smaller: the first places count more.
# Vector search, full-text search. Chosen on the development questions (3.3): with equal
# weights, full-text search pushed out the evidence of paraphrased questions.
WEIGHTS = (2, 1)


def fuse(
    rankings: Sequence[Sequence[Passage]],
    *,
    constant: int,
    limit: int,
    weights: Sequence[float] | None = None,
) -> list[Passage]:
    """Each chunk scores the sum of weight / (constant + place) over the rankings.

    On a tie the chunk that was seen first wins, so earlier rankings have priority.
    """
    scores: dict[tuple[str, int], float] = {}
    passages: dict[tuple[str, int], Passage] = {}
    for ranking, weight in zip(rankings, weights or [1] * len(rankings), strict=True):
        for place, passage in enumerate(ranking, start=1):
            key = (passage.source_key, passage.chunk_index)
            scores[key] = scores.get(key, 0.0) + weight / (constant + place)
            passages.setdefault(key, passage)
    # sorted() is stable: equal scores keep the order in which they were seen.
    best = sorted(scores, key=lambda key: scores[key], reverse=True)[:limit]
    return [replace(passages[key], score=scores[key]) for key in best]


async def hybrid_search(
    session: AsyncSession, vector: Sequence[float], question: str, *, model: str, limit: int
) -> list[Passage]:
    """The `limit` best chunks of both searches. The score is the fused one, at most 3/61."""
    by_meaning = await search(session, vector, model=model, limit=DEPTH)
    if not by_meaning:
        return []  # Nothing is ingested for this embedding model. Matching words would hide that.
    by_words = await keyword_search(session, question, limit=DEPTH)
    return fuse([by_meaning, by_words], constant=CONSTANT, weights=WEIGHTS, limit=limit)
