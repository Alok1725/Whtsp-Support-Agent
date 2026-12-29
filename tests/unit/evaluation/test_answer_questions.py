"""The labels of the answer questions, checked against the documents and the grader."""

import re
from collections import Counter

import pytest

from app.llm.base import Generation
from app.rag.documents import load_documents, split_text
from app.rag.grounding import Verdict
from app.services.replies import Answer, Reply
from evaluation.grading import IMPROVEMENT_QUESTIONS_FILE, grade, load_answer_questions, matches
from evaluation.metrics import normalise as squeeze
from evaluation.questions import load_questions
from phase0.chunking_experiment import CASES
from phase0.limitations import SCENARIOS
from scripts.ingest import DOCUMENTS

pytestmark = pytest.mark.unit

QUESTIONS = load_answer_questions()
NEW = load_answer_questions(IMPROVEMENT_QUESTIONS_FILE)  # 4.2b
TEXTS = {document.source_key: document.text for document in load_documents(DOCUMENTS)}
EVERYTHING = "\n".join(TEXTS.values())


def test_the_mix_and_the_two_halves() -> None:
    mix = {"direct": 10, "paraphrase": 10, "codes_and_typos": 10, "multi_part": 8, "two_documents": 8, "ambiguous": 8,
           "no_answer": 10, "out_of_scope": 6, "misleading": 6, "wants_human": 4}
    assert Counter(q.type for q in QUESTIONS) == mix
    assert Counter((q.type, q.split) for q in QUESTIONS) == {(k, s): n / 2 for k, n in mix.items() for s in ("dev", "test")}


def test_the_questions_are_new() -> None:
    texts = [q.question for q in QUESTIONS]
    used = {q.question for q in load_questions()} | {c[0] for c in CASES} | {s.question for s in SCENARIOS}
    assert len(set(texts)) == len(texts) == len({q.id for q in QUESTIONS}) and not set(texts) & used


def test_the_new_questions_are_new_and_evenly_split() -> None:
    assert Counter((q.type, q.split) for q in NEW) == {
        (kind, split): 6 for kind in ("condition", "several_parts") for split in ("practice", "check")}
    texts, ids = [{getattr(q, name) for q in NEW} for name in ("question", "id")]
    assert len(texts) == len(ids) == 24
    assert not texts & ({q.question for q in QUESTIONS} | {q.question for q in load_questions()})
    assert not ids & {q.id for q in QUESTIONS}


@pytest.mark.parametrize("q", QUESTIONS + NEW, ids=lambda q: q.id)
def test_the_label_is_consistent(q) -> None:
    assert set(q.behaviour) <= {"answer", "refuse", "human"} and q.behaviour
    if "answer" not in q.behaviour:
        assert not (q.facts or q.evidence or q.expected)
        return
    assert q.facts and q.evidence
    # The expected answer must itself be graded as correct.
    reply = Reply("", answer=Answer(Verdict("supported", text=q.expected), [], [Generation("", 0, 0, 0)], ""))
    assert grade(q, reply).grade == "correct"
    if q.type == "ambiguous":
        return  # The evidence is only one of several possible answers.
    # Each fact is in the evidence, not only in my head.
    evidence = " ".join(text for _, text in q.evidence)
    assert [fact for fact in q.facts if not matches(fact, evidence)] == []


@pytest.mark.parametrize("q", [q for q in QUESTIONS + NEW if q.evidence], ids=lambda q: q.id)
def test_the_evidence_is_in_one_chunk_of_the_named_document(q) -> None:
    for document, text in q.evidence:
        assert squeeze(EVERYTHING).count(squeeze(text)) == 1
        assert any(squeeze(text) in squeeze(chunk) for chunk in split_text(TEXTS[document]))


@pytest.mark.parametrize("q", [q for q in QUESTIONS if q.absent], ids=lambda q: q.id)
def test_the_documents_really_do_not_answer(q) -> None:
    assert not re.search(rf"\b({q.absent})\b", EVERYTHING, re.IGNORECASE)
