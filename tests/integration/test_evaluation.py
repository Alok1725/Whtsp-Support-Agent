"""The evaluation against a real PostgreSQL, with a fake embedding model."""

import pytest

from app.rag.documents import SourceDocument
from app.rag.ingestion import ingest
from evaluation.questions import Question
from evaluation.retrieval import (
    NotIngested,
    Outcome,
    QueryCache,
    answerable_below_limit,
    check_documents,
    evaluate,
    hybrid_searcher,
    keyword_searcher,
    report,
    vector_search,
)
from tests.fakes import FakeLLM

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

DOCUMENTS = [SourceDocument("hostel", "Hostel", "Hostel gates close late."), SourceDocument("fees", "Fees", "Tuition fees are high.")]
QUESTIONS = [Question("1", "direct", "dev", "hostel gates", (("hostel", "gates close"),)),
             Question("2", "two_documents", "dev", "tuition fees", (("fees", "Tuition fees"), ("hostel", "gates"))),
             Question("3", "no_answer", "dev", "pool", ())]


@pytest.fixture
def sessions(owner_sessions):
    """The evaluation is a tool of the developer and uses the owner's connection."""
    return owner_sessions


async def test_every_question_is_searched_and_scored(sessions, tmp_path) -> None:
    await ingest(sessions, FakeLLM(), DOCUMENTS)
    outcomes = await evaluate(sessions, vector_search(sessions, FakeLLM(), QueryCache(tmp_path / "q.json")), QUESTIONS)
    assert [outcome.ranks for outcome in outcomes] == [[1], [1, 2], []]
    assert all(0 <= outcome.best_score <= 1.01 for outcome in outcomes)


async def test_an_outdated_database_is_an_error_not_a_bad_score(sessions, tmp_path) -> None:
    await ingest(sessions, FakeLLM(), DOCUMENTS[:1])
    with pytest.raises(NotIngested):
        await evaluate(sessions, vector_search(sessions, FakeLLM(), QueryCache(tmp_path / "q.json")), QUESTIONS)


async def test_a_question_is_embedded_only_once(tmp_path) -> None:
    class Counts(FakeLLM):
        calls = 0

        async def embed_queries(self, questions):
            self.calls += len(questions)
            return await super().embed_queries(questions)

    llm = Counts()
    first = await QueryCache(tmp_path / "q.json").vector(llm, "hostel")
    assert await QueryCache(tmp_path / "q.json").vector(llm, "hostel") == first
    assert llm.calls == 1
    llm.embedding_model = "another"
    await QueryCache(tmp_path / "q.json").vector(llm, "hostel")
    assert llm.calls == 2


async def test_a_missing_document_is_noticed_even_without_a_question_about_it(sessions) -> None:
    await ingest(sessions, FakeLLM(), DOCUMENTS)
    await check_documents(sessions, FakeLLM(), DOCUMENTS)
    for documents in (DOCUMENTS[:1], [*DOCUMENTS, SourceDocument("bus", "Bus", "New.")],
                      [DOCUMENTS[0], SourceDocument("fees", "Fees", "Changed.")]):
        with pytest.raises(NotIngested):
            await check_documents(sessions, FakeLLM(), documents)


def test_the_report_counts_and_names_what_was_missed() -> None:
    outcomes = [Outcome(QUESTIONS[0], [4], 0.7), Outcome(QUESTIONS[1], [1, None], 0.9), Outcome(QUESTIONS[2], [], 0.8)]
    text = report(outcomes)
    [total] = [line.split() for line in text.splitlines() if line.startswith("all")]
    assert total == ["all", "2", "1/2", "1/2", "2/2", "0.25", "0.62"]
    assert "[4] hostel gates" in text and "[1, None] tuition fees" in text
    assert answerable_below_limit(outcomes) == (0.8, 1)


async def test_the_keyword_search_is_scored_the_same_way(sessions) -> None:
    await ingest(sessions, FakeLLM(), DOCUMENTS)
    outcomes = await evaluate(sessions, keyword_searcher(sessions), QUESTIONS)
    assert [outcome.ranks for outcome in outcomes] == [[1], [1, None], []]
    assert outcomes[2].best_score is None  # "pool" is in no document, so there is no result at all.


def test_questions_without_any_result_are_counted() -> None:
    outcomes = [Outcome(QUESTIONS[0], [None], None), Outcome(QUESTIONS[1], [1, None], 0.9), Outcome(QUESTIONS[2], [], None)]
    assert "No result at all: 1 of 2 answerable, 1 of 1 without an answer" in report(outcomes)
    assert answerable_below_limit(outcomes) == (0.0, 1)


async def test_the_hybrid_search_is_scored_the_same_way(sessions, tmp_path) -> None:
    await ingest(sessions, FakeLLM(), DOCUMENTS)
    find = hybrid_searcher(sessions, FakeLLM(), QueryCache(tmp_path / "q.json"))
    assert [outcome.ranks for outcome in await evaluate(sessions, find, QUESTIONS)] == [[1], [1, 2], []]
