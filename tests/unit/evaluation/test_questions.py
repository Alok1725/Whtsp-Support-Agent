"""The test questions themselves: a wrong label would make every score wrong."""

from collections import Counter

import pytest

from app.rag.documents import CHUNK_OVERLAP, load_documents, split_text
from evaluation.metrics import normalise
from evaluation.questions import load_questions
from phase0.chunking_experiment import CASES
from scripts.ingest import DOCUMENTS

pytestmark = pytest.mark.unit

QUESTIONS = load_questions()
TEXTS = {document.source_key: document.text for document in load_documents(DOCUMENTS)}


def test_the_mix_and_the_two_halves() -> None:
    kinds = Counter((question.type, question.split) for question in QUESTIONS)
    for kind, count in [("direct", 4), ("paraphrase", 4), ("exact_term", 4), ("look_alike", 4),
                        ("two_documents", 3), ("no_answer", 3)]:
        assert kinds.pop((kind, "dev")) == kinds.pop((kind, "test")) == count
    assert not kinds


def test_no_question_is_used_twice_or_was_used_for_tuning() -> None:
    texts = [question.question for question in QUESTIONS]
    assert len(set(texts)) == len(texts) == len({question.id for question in QUESTIONS})
    assert not set(texts) & {case[0] for case in CASES}


@pytest.mark.parametrize("question", QUESTIONS, ids=lambda question: question.id)
def test_the_evidence_is_right(question) -> None:
    assert len(question.evidence) == {"no_answer": 0, "two_documents": 2}.get(question.type, 1)
    for document, text in question.evidence:
        places = [key for key, body in TEXTS.items() for _ in range(normalise(body).count(normalise(text)))]
        assert places == [document]  # Exactly once in all documents.
        # Not longer than the overlap, so at least one chunk holds it whole.
        assert len(text.split()) <= CHUNK_OVERLAP
        assert any(normalise(text) in normalise(chunk) for chunk in split_text(TEXTS[document]))
