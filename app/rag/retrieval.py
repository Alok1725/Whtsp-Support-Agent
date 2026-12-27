"""Dense retrieval: the chunks whose vectors are closest to the question's.

Exact k-nearest-neighbour search: PostgreSQL compares the question with every
chunk. With a few hundred chunks that is fast, and unlike an approximate index
it never misses the best one.
"""

import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.models import Chunk, Document
from app.llm.base import LanguageModel

logger = logging.getLogger(__name__)

TOP_K = 3


class KnowledgeBaseEmpty(Exception):
    """No chunks for this embedding model. Run `python -m scripts.ingest`."""


@dataclass(frozen=True)
class Passage:
    source_key: str
    title: str
    chunk_index: int
    text: str
    score: float  # Cosine similarity: higher is closer. Not a probability.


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


class Retriever:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], llm: LanguageModel) -> None:
        self._sessions = sessions
        self._llm = llm

    async def find(self, question: str) -> list[Passage]:
        """Raises LLMError or KnowledgeBaseEmpty."""
        # Before opening a session: this call is slow and needs no connection.
        started = time.perf_counter()
        vector = await self._llm.embed_query(question)
        embedded = time.perf_counter()
        async with self._sessions() as session:
            passages = await search(session, vector, model=self._llm.embedding_model, limit=TOP_K)
        logger.info(
            "passages_found",
            extra={
                "embed_ms": round((embedded - started) * 1000),
                "search_ms": round((time.perf_counter() - embedded) * 1000),
            },
        )
        if not passages:
            raise KnowledgeBaseEmpty("There are no ingested documents to answer from.")
        return passages
