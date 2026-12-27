"""Ingestion, search and answering against a real PostgreSQL, with a fake LLM."""

from collections.abc import AsyncIterator

import numpy as np
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database.models import Chunk, Document
from app.llm.base import LLMError
from app.rag.answering import KnowledgeBaseEmpty, RagAnswerer
from app.rag.documents import SourceDocument
from app.rag.ingestion import ingest
from app.rag.retrieval import search
from phase0.chunking import Chunk as Phase0Chunk
from phase0.retrieval import VectorIndex, rank_chunks
from tests.fakes import FakeLLM, word_vector

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

HOSTEL = SourceDocument("hostel_rules", "Hostel Rules", "The hostel gates close at 10 PM.")
FEES = SourceDocument("fee_structure", "Fee Structure", "Tuition fees are due in July.")


@pytest.fixture
async def sessions(alembic_config) -> AsyncIterator[async_sessionmaker]:
    engine = create_async_engine(alembic_config.attributes["url"])
    async with engine.begin() as connection:
        await connection.execute(text("TRUNCATE documents, chunks"))
    yield async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.execute(text("TRUNCATE documents, chunks"))
    await engine.dispose()


async def stored(sessions) -> list[tuple[str, str]]:
    async with sessions() as session:
        rows = await session.execute(select(Document.source_key, Chunk.content).join(Chunk)
                                     .order_by(Document.source_key, Chunk.chunk_index))
        return [tuple(row) for row in rows]


# --- Ingestion -------------------------------------------------------------------


async def test_ingesting_stores_chunks_with_their_model(sessions) -> None:
    report = await ingest(sessions, FakeLLM(), [HOSTEL, FEES])
    assert (report.added, report.embedded_chunks) == (["fee_structure", "hostel_rules"], 2)
    assert await stored(sessions) == [("fee_structure", FEES.text), ("hostel_rules", HOSTEL.text)]
    async with sessions() as session:
        assert set(await session.scalars(select(Chunk.embedding_model))) == {"fake-embedding"}


async def test_unchanged_documents_cost_nothing(sessions) -> None:
    await ingest(sessions, FakeLLM(), [HOSTEL, FEES])
    llm = FakeLLM()
    changed = SourceDocument("fee_structure", "Fee Structure", "Tuition fees are due in August.")
    report = await ingest(sessions, llm, [HOSTEL, changed])
    assert (report.unchanged, report.updated) == (["hostel_rules"], ["fee_structure"])
    assert llm.embedded == [changed.text]
    assert await stored(sessions) == [("fee_structure", changed.text), ("hostel_rules", HOSTEL.text)]


async def test_another_embedding_model_means_embedding_everything_again(sessions) -> None:
    await ingest(sessions, FakeLLM(), [HOSTEL])
    llm = FakeLLM()
    llm.embedding_model = "newer-model"
    assert (await ingest(sessions, llm, [HOSTEL])).updated == ["hostel_rules"]


async def test_a_removed_file_is_removed_from_the_answers(sessions) -> None:
    await ingest(sessions, FakeLLM(), [HOSTEL, FEES])
    assert (await ingest(sessions, FakeLLM(), [HOSTEL])).removed == ["fee_structure"]
    assert [key for key, _ in await stored(sessions)] == ["hostel_rules"]


async def test_a_failed_ingestion_changes_nothing(sessions) -> None:
    await ingest(sessions, FakeLLM(), [HOSTEL])
    changed = SourceDocument("hostel_rules", "Hostel Rules", "New text.")
    with pytest.raises(LLMError):
        await ingest(sessions, FakeLLM(embed_error=LLMError("quota", code=429)), [changed])
    assert await stored(sessions) == [("hostel_rules", HOSTEL.text)]


# --- Search ----------------------------------------------------------------------


async def test_postgresql_ranks_exactly_like_numpy_did(sessions) -> None:
    random = np.random.default_rng(7)
    vectors, query = random.normal(size=(40, 768)), random.normal(size=768)
    async with sessions.begin() as session:
        document = Document(source_key="d", title="D", content_hash="h")
        document.chunks = [Chunk(chunk_index=i, content=str(i), embedding=list(v), embedding_model="m")
                           for i, v in enumerate(vectors)]
        session.add(document)
    chunks = [Phase0Chunk(str(i), "d", "D", str(i)) for i in range(40)]
    expected = rank_chunks(query, VectorIndex(chunks, vectors, model="m", dimensions=768), k=5)
    async with sessions() as session:
        found = await search(session, list(query), model="m", limit=5)
    assert [passage.text for passage in found] == [item.chunk.text for item in expected]
    assert [passage.score for passage in found] == pytest.approx([item.score for item in expected], abs=1e-5)


async def test_vectors_of_another_model_are_never_compared(sessions) -> None:
    await ingest(sessions, FakeLLM(), [HOSTEL])
    async with sessions() as session:
        assert await search(session, word_vector("hostel"), model="other", limit=3) == []


# --- Answering -------------------------------------------------------------------


async def test_the_best_passage_reaches_the_prompt_and_the_answer(sessions) -> None:
    await ingest(sessions, FakeLLM(), [HOSTEL, FEES])
    llm = FakeLLM("They close at 10 PM. [S1]")
    answer = await RagAnswerer(sessions, llm).answer("When do the hostel gates close?")
    assert (answer.found, answer.text, answer.sources) == (True, "They close at 10 PM.", ["Hostel Rules"])
    assert [passage.source_key for passage in answer.passages] == ["hostel_rules", "fee_structure"]
    assert HOSTEL.text in llm.prompts[0]
    assert (answer.raw_text, answer.chat_model) == ("They close at 10 PM. [S1]", "fake-chat")


async def test_without_documents_no_answer_is_generated(sessions) -> None:
    llm = FakeLLM()
    with pytest.raises(KnowledgeBaseEmpty):
        await RagAnswerer(sessions, llm).answer("When?")
    assert llm.prompts == []


async def test_no_database_connection_is_held_while_the_llm_works(sessions) -> None:
    # A slow LLM must not use up the connection pool.
    await ingest(sessions, FakeLLM(), [HOSTEL])
    pool = sessions.kw["bind"].pool
    seen: list[int] = []

    class Watching(FakeLLM):
        async def embed_query(self, question):
            seen.append(pool.checkedout())
            return await super().embed_query(question)

        async def generate(self, system_instruction, prompt):
            seen.append(pool.checkedout())
            return await super().generate(system_instruction, prompt)

    await RagAnswerer(sessions, Watching()).answer("hostel")
    assert seen == [0, 0]
