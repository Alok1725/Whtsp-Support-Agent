"""Both searches together against a real PostgreSQL."""

import pytest

from app.rag.documents import SourceDocument
from app.rag.fusion import hybrid_search
from app.rag.ingestion import ingest
from tests.fakes import FakeLLM, word_vector

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

TEXTS = {"hostel": "Hostel gates close late.", "fees": "Tuition fees are high.", "mess": "Dinner is served."}


async def run(sessions, *, vector_of: str, question: str, limit: int = 3):
    async with sessions() as session:
        return await hybrid_search(
            session, word_vector(vector_of), question, model="fake-embedding", limit=limit)


@pytest.fixture(autouse=True)
async def documents(owner_sessions) -> None:
    await ingest(owner_sessions, FakeLLM(), [SourceDocument(k, k.title(), v) for k, v in TEXTS.items()])


async def test_each_search_contributes(sessions) -> None:
    # The vector means hostel, the words say fees.
    found = await run(sessions, vector_of="hostel gates close", question="fees")
    assert found[0].source_key == "fees" and found[1].source_key == "hostel"
    assert len(found) == 3


async def test_without_a_common_word_the_vector_order_remains(sessions) -> None:
    found = await run(sessions, vector_of="dinner served", question="swimming")
    assert found[0].source_key == "mess" and len(found) == 3
    assert found[0].score == pytest.approx(2 / 61)  # Vector search counts double.


async def test_the_limit(sessions) -> None:
    assert len(await run(sessions, vector_of="hostel", question="fees", limit=1)) == 1
