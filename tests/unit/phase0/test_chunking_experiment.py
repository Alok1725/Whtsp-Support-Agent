"""Unit tests for the chunk-size experiment's scoring and its test data."""

from pathlib import Path

import pytest

from phase0.chunking import Chunk
from phase0.chunking_experiment import CASES, evidence_rank
from phase0.documents import load_documents
from phase0.retrieval import RetrievedChunk


def results(*texts: str) -> list[RetrievedChunk]:
    return [
        RetrievedChunk(Chunk(f"d#{i}", "d", "T", text), 0.5, i)
        for i, text in enumerate(texts, start=1)
    ]


@pytest.mark.unit
def test_evidence_rank_is_first_chunk_with_the_whole_evidence() -> None:
    ranked = results("fee is", "the fee is\nRs. 500 now", "fee is Rs. 500")

    assert evidence_rank(ranked, "fee is Rs. 500") == 2  # line break ignored


@pytest.mark.unit
def test_evidence_split_across_chunks_is_not_found() -> None:
    assert evidence_rank(results("the fee is", "Rs. 500"), "fee is Rs. 500") is None


@pytest.mark.unit
@pytest.mark.parametrize("question,doc_id,evidence", CASES)
def test_every_evidence_string_exists_in_its_document(question, doc_id, evidence) -> None:
    # A typo here would look like a retrieval failure.
    documents = {d.doc_id: d for d in load_documents(Path("data/college_docs"))}

    assert evidence in documents[doc_id].text
