"""The four versions of 4.3 against a real PostgreSQL, with a fake model."""

import pytest

from app.rag.documents import SourceDocument
from app.rag.ingestion import ingest
from evaluation.grading import AnswerQuestion
from evaluation.searches import VERSIONS, Pace, ask, finder
from tests.fakes import NOTHING_FOUND, FakeLLM, draft

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

TEXTS = {"hostel": "Gates close at 10 PM.", "fees": "Tuition fees are high.", "mess": "Dinner is served.",
         "library": "Books are lent.", "bus": "The bus leaves early.", "sport": "The hall is open.",
         "exam": "Marks are published."}


@pytest.fixture
def sessions(owner_sessions):
    """The evaluation is a tool of the developer and uses the owner's connection."""
    return owner_sessions


@pytest.fixture(autouse=True)
async def documents(sessions) -> None:
    await ingest(sessions, FakeLLM(), [SourceDocument(k, k.title(), v) for k, v in TEXTS.items()])


async def test_each_version_uses_its_own_search_and_number_of_passages(sessions) -> None:
    llm = FakeLLM()
    found = {v.name: await finder(v, sessions, llm).find("When do the gates close, and the fees?") for v in VERSIONS}
    assert {name: len(passages) for name, passages in found.items()} == {
        "vector-5": 5, "hybrid-5": 5, "keyword-5": 2, "vector-3": 3}
    assert found["vector-5"][:3] == found["vector-3"]
    assert {p.source_key for p in found["keyword-5"]} == {"hostel", "fees"}  # Only with a common word.
    assert found["hybrid-5"][0].score < 0.05 < found["vector-5"][0].score  # Fused by places.


async def test_a_whole_run(sessions, tmp_path) -> None:
    questions = [
        AnswerQuestion("direct-1", "direct", "test", "When do the gates close?", ("answer",), "", ("10",), (),
                       (("hostel", "close at 10 PM"),)),
        AnswerQuestion("no_answer-1", "no_answer", "test", "Swimming pool?", ("refuse",), "", (), (), ()),
    ]
    class ByQuestion(FakeLLM):
        async def generate(self, system_instruction, prompt, *, schema):
            self.answers = (NOTHING_FOUND if "Swimming" in prompt else draft(),)
            return await super().generate(system_instruction, prompt, schema=schema)

    rows = await ask(
        ByQuestion(), questions, 1, lambda version, shared: finder(version, sessions, shared),
        {v.name: tmp_path / f"{v.name}.json" for v in VERSIONS}, {v.name: {} for v in VERSIONS}, pace=Pace(0),
    )
    for version in VERSIONS:
        assert [(row["id"], row["grade"]) for row in rows[version.name]] == [
            ("direct-1", "correct"), ("no_answer-1", "correct")]
    assert rows["keyword-5"][1]["passages"] == []  # No word in common: nothing found, politely refused.
    assert all(row["search_ms"] >= 0 for found in rows.values() for row in found)
