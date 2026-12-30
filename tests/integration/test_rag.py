"""Ingestion, search and answering against a real PostgreSQL, with a fake LLM."""

from collections.abc import AsyncIterator

import numpy as np
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database.models import Chunk, Document
from app.llm.base import LLMError
from app.rag.documents import SourceDocument
from app.rag.ingestion import ingest
from app.rag.retrieval import search
from app.rag.retriever import KnowledgeBaseEmpty, Retriever
from app.workflow.graph import Workflow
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
    llm = FakeLLM()
    reply = await Workflow(llm, Retriever(sessions, llm)).reply("text", "When do the hostel gates close?")
    assert reply.text == "They close at 10 PM.\n\nSource: Hostel Rules"
    assert [passage.source_key for passage in reply.answer.passages] == ["hostel_rules", "fee_structure"]
    assert HOSTEL.text in llm.prompts[0]


async def test_without_documents_nothing_can_be_found(sessions) -> None:
    with pytest.raises(KnowledgeBaseEmpty):
        await Retriever(sessions, FakeLLM()).find("When?")


async def test_a_follow_up_is_also_searched_with_the_earlier_questions(sessions) -> None:
    texts = {"gates": "hostel gates close ten", "sunday": "sunday mess lunch", "fees": "fees july",
             "library": "library books", "sport": "sport hall", "bus": "bus pass"}
    await ingest(sessions, FakeLLM(), [SourceDocument(key, key, text) for key, text in texts.items()])
    retriever = Retriever(sessions, FakeLLM())
    assert len(await retriever.find("sunday?")) == 5
    assert len(await Retriever(sessions, FakeLLM(), top_k=3).find("sunday?")) == 3
    found = [passage.source_key for passage in await retriever.find("sunday?", ["When do the hostel gates close?"])]
    assert found[0] == "sunday" and "gates" in found  # The question alone still counts after a change of topic.
    assert len(found) == len(set(found)) <= 4


async def test_a_question_is_searched_by_meaning_and_by_words(sessions) -> None:
    texts = {"gates": "Hostel gates close late.", "fees": "Tuition fees.", "exam": "Course EC-302 is hard."}
    await ingest(sessions, FakeLLM(), [SourceDocument(key, key, text) for key, text in texts.items()])

    class MeansHostel(FakeLLM):
        async def embed_queries(self, questions):
            return [word_vector("hostel gates close") for _ in questions]

    async def best(*earlier: str, **settings) -> list[str]:
        found = await Retriever(sessions, MeansHostel(), **settings).find("ec 302", earlier)
        return [passage.source_key for passage in found]

    # Only full-text search sees the code. It lifts the passage from the last places.
    assert (await best())[0] == "exam"
    assert (await best(hybrid=False))[0] == "gates"
    # With earlier questions the bot uses vector search alone (measured in 4.3).
    assert (await best("Which courses are there?"))[0] == "gates"


async def test_chunks_of_another_embedding_model_are_not_found_by_their_words(sessions) -> None:
    await ingest(sessions, FakeLLM(), [HOSTEL])
    llm = FakeLLM()
    llm.embedding_model = "newer-model"  # Nobody has ingested again yet.
    with pytest.raises(KnowledgeBaseEmpty):
        await Retriever(sessions, llm).find("hostel gates")


async def test_no_database_connection_is_held_while_the_llm_works(sessions) -> None:
    # A slow LLM must not use up the connection pool.
    await ingest(sessions, FakeLLM(), [HOSTEL])
    pool = sessions.kw["bind"].pool
    seen: list[int] = []

    class Watching(FakeLLM):
        async def embed_queries(self, questions):
            seen.append(pool.checkedout())
            return await super().embed_queries(questions)

        async def generate(self, *args, **kwargs):
            seen.append(pool.checkedout())
            return await super().generate(*args, **kwargs)

    llm = Watching()
    await Workflow(llm, Retriever(sessions, llm)).reply("text", "hostel")
    assert seen == [0, 0]


async def test_the_log_shows_how_long_embedding_and_searching_took(sessions, caplog) -> None:
    caplog.set_level("INFO")
    await ingest(sessions, FakeLLM(), [HOSTEL])
    await Retriever(sessions, FakeLLM()).find("private question")
    [record] = [record for record in caplog.records if record.message == "passages_found"]
    assert record.embed_ms >= 0 and record.search_ms >= 0 and record.search == "hybrid"
    assert "private" not in str(record.__dict__)
