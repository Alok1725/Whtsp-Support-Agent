"""Finds the passages for a message: the one place that decides how the bot searches."""

import logging
import time
from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.llm.base import LanguageModel
from app.rag.fusion import hybrid_search
from app.rag.retrieval import Passage, search

logger = logging.getLogger(__name__)

# Measured in 4.2b: with three, the needed passage was sometimes in fourth place.
TOP_K = 5
# With earlier questions there are two searches. Measured in 2.4: the new question alone
# misses follow-ups ("And on Sunday?"); joined with earlier ones it misses changes of
# topic. The best two of each found all of both.
TOP_K_EACH = 2


class KnowledgeBaseEmpty(Exception):
    """No chunks for this embedding model. Run `python -m scripts.ingest`."""


class Retriever:
    """Hybrid search for a question on its own, vector search if there are earlier ones.

    Hybrid search gave fewer wrong replies in 4.3, but only questions on their own were
    tested. With the best two of each search it lost the passage after 6 of 56 changes of
    topic, vector search after none.
    """

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        llm: LanguageModel,
        *,
        top_k: int = TOP_K,
        hybrid: bool = True,
    ) -> None:
        self._sessions = sessions
        self._llm = llm
        self._top_k = top_k
        self._hybrid = hybrid

    async def find(self, question: str, earlier: Sequence[str] = ()) -> list[Passage]:
        """Raises LLMError or KnowledgeBaseEmpty."""
        texts = [question, " ".join([*earlier, question])] if earlier else [question]
        limit = TOP_K_EACH if earlier else self._top_k
        hybrid = self._hybrid and not earlier
        model = self._llm.embedding_model
        # Before opening a session: this call is slow and needs no connection.
        started = time.perf_counter()
        vectors = await self._llm.embed_queries(texts)
        embedded = time.perf_counter()
        async with self._sessions() as session:
            if hybrid:
                found = [await hybrid_search(session, vectors[0], question, model=model, limit=limit)]
            else:
                found = [await search(session, vector, model=model, limit=limit) for vector in vectors]
        # Rank by rank, the question alone first, each passage once.
        merged: dict[tuple[str, int], Passage] = {}
        for same_rank in zip(*found, strict=True):
            for passage in same_rank:
                merged.setdefault((passage.source_key, passage.chunk_index), passage)
        passages = list(merged.values())
        logger.info(
            "passages_found",
            extra={
                "search": "hybrid" if hybrid else "vector",
                "searches": len(texts),
                "embed_ms": round((embedded - started) * 1000),
                "search_ms": round((time.perf_counter() - embedded) * 1000),
            },
        )
        if not passages:
            raise KnowledgeBaseEmpty("There are no ingested documents to answer from.")
        return passages
