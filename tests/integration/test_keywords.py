"""Full-text search against a real PostgreSQL."""

import pytest
from sqlalchemy import text

from app.rag.documents import SourceDocument
from app.rag.ingestion import ingest
from app.rag.keywords import keyword_search
from tests.fakes import FakeLLM

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

TEXTS = {
    "gates": "The hostel gates close at 10 PM.",
    "library": "The library closes at 9 PM. Library books are free.",
    "dsp": "EC-301 covers filters. The prerequisite is EC-201.",
    "micro": "EC-302 covers interrupts. The prerequisite is EC-202.",
}


@pytest.fixture
async def find(sessions, owner_sessions):
    await ingest(owner_sessions, FakeLLM(), [SourceDocument(key, key.title(), body) for key, body in TEXTS.items()])

    async def run(question: str, limit: int = 10) -> list[str]:
        async with sessions() as session:
            return [p.source_key for p in await keyword_search(session, question, limit=limit)]

    return run


async def test_other_forms_of_a_word_match(find) -> None:
    assert await find("closing") == ["gates", "library"]


@pytest.mark.parametrize("typed", ["EC-302", "ec302", "EC 302", "ec 302"])
async def test_a_code_finds_only_its_own_course(find, typed) -> None:
    assert await find(typed) == ["micro"]


async def test_every_code_in_a_passage_can_be_found(find) -> None:
    assert await find("EC-201") == ["dsp"]
    assert await find("EC-202") == ["micro"]


async def test_one_common_word_is_enough_and_more_rank_higher(find) -> None:
    assert await find("Does the library close its gates and swimming pool?") == ["library", "gates"]
    assert await find("Do the hostel gates close before the library?") == ["gates", "library"]


async def test_the_limit_and_a_complete_passage(sessions, find) -> None:
    assert len(await find("PM prerequisite", limit=2)) == 2
    async with sessions() as session:
        [passage] = await keyword_search(session, "interrupts", limit=3)
    assert (passage.title, passage.chunk_index, passage.text) == ("Micro", 0, TEXTS["micro"])  # The original text.
    assert passage.score > 0


@pytest.mark.parametrize("question", ["What is it?", "", "???", "swimming", "नमस्ते"])
async def test_nothing_in_common_means_no_result(find, question) -> None:
    assert await find(question) == []


@pytest.mark.security
@pytest.mark.parametrize("hostile", ["library & ! | <-> (", "library:* 'x", "'); DROP TABLE chunks; --library",
                                     "library \\ ' & ' |", "http://x.y/library?a=1&b='|'"])
async def test_operators_and_sql_are_only_words(find, hostile) -> None:
    await find(hostile)
    assert await find("library") == ["library"]


async def test_the_database_keeps_the_words_up_to_date(owner_sessions) -> None:
    # A generated column: an UPDATE outside our code changes it as well.
    await ingest(owner_sessions, FakeLLM(), [SourceDocument("a", "A", "old words")])
    async with owner_sessions.begin() as session:
        await session.execute(text("UPDATE chunks SET content = 'swimming pool'"))
        assert len(await keyword_search(session, "swimming", limit=3)) == 1
        assert await keyword_search(session, "words", limit=3) == []


async def test_the_index_can_serve_the_search(sessions, find) -> None:
    async with sessions() as session:
        await session.execute(text("SET LOCAL enable_seqscan = off"))
        plan = "\n".join(await session.scalars(text(
            "EXPLAIN SELECT id FROM chunks WHERE search_words @@ plainto_tsquery('english', 'library')")))
    assert "ix_chunks_search_words" in plan
