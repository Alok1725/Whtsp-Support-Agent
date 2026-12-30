"""Dense retrieval: the chunks whose vectors are closest to the question's.

Exact k-nearest-neighbour search: PostgreSQL compares the question with every
chunk. With a few hundred chunks that is fast, and unlike an approximate index
it never misses the best one.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Chunk, Document


@dataclass(frozen=True)
class Passage:
    source_key: str
    title: str
    chunk_index: int
    text: str
    # Higher is better, not a probability. Cosine similarity in vector search, at most 0.05
    # after fusion: scores of different searches can't be compared.
    score: float


async def search(
    session: AsyncSession, vector: Sequence[float], *, model: str, limit: int
) -> list[Passage]:
    """The `limit` best chunks, best first. Always finds some, relevant or not."""
    distance = Chunk.embedding.cosine_distance(vector)  # The <=> operator: 1 - similarity.
    rows = await session.execute(
        select(Document.source_key, Document.title, Chunk.chunk_index, Chunk.content, distance)
        .join(Document, Chunk.document_id == Document.id)
        # Vectors from different models cannot be compared.
        .where(Chunk.embedding_model == model)
        .order_by(distance, Chunk.id)
        .limit(limit)
    )
    return [Passage(key, title, index, text, 1 - dist) for key, title, index, text, dist in rows]
