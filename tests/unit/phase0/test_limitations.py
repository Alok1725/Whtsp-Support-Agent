"""Unit tests for phase0.limitations: naming the stage that caused a failure."""

from pathlib import Path

import pytest

from phase0.chunking import Chunk
from phase0.documents import Document, load_documents
from phase0.limitations import SCENARIOS, Stage, diagnose
from phase0.retrieval import RetrievedChunk

DOCUMENTS = [Document("fees", "Fees", "The hostel fee is Rs. 500 per term. The mess is open daily.")]
WHOLE = Chunk("fees#0", "fees", "Fees", "The hostel fee is\nRs. 500 per term.")
OTHER = Chunk("fees#1", "fees", "Fees", "The mess is open daily.")
# Currency included: r"\b500\b" would also match the invented "$3,500".
RS_500 = r"Rs\. 500\b"
EVIDENCE = ("hostel fee is Rs. 500",)


def run(answer: str, *, documents=DOCUMENTS, chunks=(WHOLE, OTHER), retrieved=(WHOLE,),
        evidence=EVIDENCE, facts=(RS_500,), abstained=False) -> Stage:
    results = [RetrievedChunk(c, 0.9, i) for i, c in enumerate(retrieved, start=1)]
    return diagnose(
        answer, abstained=abstained, facts=facts, evidence=evidence,
        documents=documents, chunks=list(chunks), retrieved=results,
    )


@pytest.mark.unit
def test_correct_answer() -> None:
    assert run("It is Rs. 500 [S1].") is Stage.CORRECT


@pytest.mark.unit
def test_correct_answer_wins_even_if_evidence_was_cut() -> None:
    # Observed in exploration: the model can answer from a partial sentence.
    cut = Chunk("fees#0", "fees", "Fees", "fee is Rs. 500")

    assert run("Rs. 500", chunks=[cut], retrieved=[cut]) is Stage.CORRECT


@pytest.mark.unit
def test_evidence_missing_from_documents_is_a_source_failure() -> None:
    assert run("It is $3,500.", documents=[], chunks=[], retrieved=[]) is Stage.SOURCE


@pytest.mark.unit
def test_evidence_split_by_a_boundary_is_a_chunking_failure() -> None:
    parts = [Chunk("a", "fees", "F", "The hostel fee"), Chunk("b", "fees", "F", "is Rs. 500")]

    assert run("Not stated.", chunks=parts, retrieved=parts[:1]) is Stage.CHUNKING


@pytest.mark.unit
def test_evidence_not_in_top_k_is_a_retrieval_failure() -> None:
    assert run("not found", retrieved=[OTHER], abstained=True) is Stage.RETRIEVAL


@pytest.mark.unit
def test_evidence_retrieved_but_answer_wrong_is_a_generation_failure() -> None:
    assert run("It is Rs. 900.") is Stage.GENERATION


@pytest.mark.unit
def test_partial_answer_is_not_correct() -> None:
    # Two facts needed, one given; the second one's evidence was not retrieved.
    result = run(
        "Rs. 500", evidence=(*EVIDENCE, "mess is open daily"), facts=(RS_500, "daily")
    )

    assert result is Stage.RETRIEVAL


@pytest.mark.unit
def test_earliest_broken_stage_is_reported() -> None:
    # One fact is missing from the documents, another only from the top K.
    # Fixing retrieval first would not help, so SOURCE is reported.
    result = run("?", evidence=("mess is open daily", "pool opens at 6"), facts=("daily", "6"))

    assert result is Stage.SOURCE


@pytest.mark.unit
@pytest.mark.parametrize("abstained,expected", [
    (True, Stage.CORRECT_ABSTENTION), (False, Stage.GENERATION),
])
def test_unanswerable_question(abstained: bool, expected: Stage) -> None:
    assert run("...", evidence=(), facts=(), abstained=abstained) is expected


@pytest.mark.unit
@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.name)
def test_scenario_evidence_really_exists_in_the_college_documents(scenario) -> None:
    # A typo would be reported as a SOURCE failure and mislead us.
    corpus = " ".join(" ".join(d.text.split()) for d in load_documents(Path("data/college_docs")))

    for evidence in scenario.evidence:
        assert evidence in corpus
