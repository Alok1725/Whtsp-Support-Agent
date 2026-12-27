"""Naive RAG: one search, one prompt, one answer."""

import logging
import time
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.llm.base import Generation, LanguageModel
from app.rag.prompt import SYSTEM_INSTRUCTION, build_prompt, read_answer
from app.rag.retrieval import Passage, search

logger = logging.getLogger(__name__)

TOP_K = 3


class KnowledgeBaseEmpty(Exception):
    """No chunks for this embedding model. Run `python -m scripts.ingest`."""


@dataclass(frozen=True)
class Answer:
    """The answer and how it was made, so that a wrong one can be explained."""

    found: bool
    text: str
    sources: list[str]  # Titles of the cited documents.
    passages: list[Passage]
    raw_text: str
    generation: Generation
    chat_model: str
    duration_ms: int


class RagAnswerer:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], llm: LanguageModel) -> None:
        self._sessions = sessions
        self._llm = llm

    async def answer(self, question: str) -> Answer:
        """Raises LLMError or KnowledgeBaseEmpty."""
        started = time.perf_counter()
        vector = await self._llm.embed_query(question)
        # The connection goes back to the pool before the slow LLM call.
        async with self._sessions() as session:
            passages = await search(
                session, vector, model=self._llm.embedding_model, limit=TOP_K
            )
        if not passages:
            raise KnowledgeBaseEmpty("There are no ingested documents to answer from.")

        generation = await self._llm.generate(SYSTEM_INSTRUCTION, build_prompt(question, passages))
        found, text, sources = read_answer(generation.text, passages)
        answer = Answer(
            found=found,
            text=text,
            sources=sources,
            passages=passages,
            raw_text=generation.text,
            generation=generation,
            chat_model=self._llm.chat_model,
            duration_ms=round((time.perf_counter() - started) * 1000),
        )
        logger.info(
            "question_answered",
            extra={
                "found": found,
                "cited": len(sources),
                "best_score": round(passages[0].score, 3),
                "input_tokens": generation.input_tokens,
                "output_tokens": generation.output_tokens,
                "duration_ms": answer.duration_ms,
            },
        )
        return answer
