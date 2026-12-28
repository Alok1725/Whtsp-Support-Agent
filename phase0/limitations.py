"""Milestone 0.4: where naive RAG fails, and which stage is responsible.

Run from the project root (8 chat calls):
    python -m phase0.limitations

Each scenario reproduces a behaviour seen while exploring. `expected` is what
we predict; LLM output varies, so a run may differ and the script says so.
"""

import os
import re
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from enum import StrEnum

from dotenv import load_dotenv

from phase0.chunking import Chunk, chunk_documents
from phase0.config import load_gemini_settings
from phase0.documents import Document, load_documents
from phase0.embeddings import EmbeddingCache
from phase0.llm_call import build_request, create_client, generate
from phase0.rag import (
    CACHE_PATH,
    CHUNK_OVERLAP,
    CHUNK_SIZE,
    DIMENSIONS,
    DOCUMENTS_PATH,
    PHASE0_DOCUMENTS,
    NOT_FOUND_MESSAGE,
    RAG_SYSTEM_INSTRUCTION,
    TOP_K,
    build_prompt,
)
from phase0.retrieval import RetrievedChunk, build_index, retrieve

# Deliberately bad: no "use only the sources", and it pushes for an answer.
CARELESS_INSTRUCTION = (
    "You are a friendly helpdesk assistant for Greenfield College. Always give the "
    "student a specific, helpful answer in at most three sentences."
)

OUTDATED_NOTICE = Document(
    "hostel_notice",
    "Hostel Notice",
    "The hostel gates close at 9:00 PM on Sunday. "
    "Students must be inside the hostel by 9:00 PM on Sunday.",
)

MAX_PARALLEL_CALLS = 4  # chat calls are independent; the limit is 15 per minute


class Stage(StrEnum):
    """The outcome, or the earliest pipeline stage that caused the failure."""

    CORRECT = "correct"
    CORRECT_ABSTENTION = "correct abstention"
    SOURCE = "source"  # the documents don't contain the evidence
    CHUNKING = "chunking"  # no single chunk contains it whole
    RETRIEVAL = "retrieval"  # a chunk has it, but it isn't in the top K
    GENERATION = "generation"  # the LLM had it and still answered wrongly


@dataclass(frozen=True)
class Scenario:
    """One experiment. `facts` are regexes that a complete answer must match."""

    name: str
    question: str
    expected: Stage
    facts: tuple[str, ...] = ()
    evidence: tuple[str, ...] = ()
    size: int = CHUNK_SIZE
    overlap: int = CHUNK_OVERLAP
    k: int = TOP_K
    use_rag: bool = True
    outdated_hostel_rules: bool = False


_SUNDAY = Scenario(
    "control: everything works", "When do the hostel gates close on Sunday?",
    Stage.CORRECT, facts=(r"11(:00)?\s*PM",), evidence=("11:00 PM on Saturday and Sunday",),
)
_EXAM = Scenario(
    "false abstention (K=3)",
    "What are all the reasons a student can be stopped from writing an examination?",
    Stage.RETRIEVAL,
    facts=(r"\b75\b", r"unpaid|\b30 days\b"),
    evidence=(
        "is not allowed to write the end-semester examination",
        "cannot register for examinations",
    ),
)

SCENARIOS: list[Scenario] = [
    _SUNDAY,
    Scenario(
        "no documents, careless prompt", "How much is the hostel fee?", Stage.SOURCE,
        facts=(r"24,000", r"36,000"), evidence=("The hostel fee is Rs. 24,000 per semester",),
        use_rag=False,
    ),
    Scenario(
        "not in the documents", "What is the fine for returning a library book late?",
        Stage.CORRECT_ABSTENTION,
    ),
    Scenario(
        "answer cut by a chunk boundary",
        "What CGPA do I need for the merit scholarship and how much does it cover?",
        Stage.CHUNKING, facts=(r"9\.0", r"\b50\s*(%|per)"),
        evidence=("The merit scholarship covers 50 percent of tuition for students with a "
                  "CGPA of 9.0 or higher.",),
        size=25, overlap=5, k=1,
    ),
    _EXAM,
    replace(_EXAM, name="silently incomplete (K=8)", k=8),
    Scenario(
        "list everything", "List every fine, charge and fee that a student might have to pay.",
        Stage.RETRIEVAL, facts=(r"Rs\. 500\b", r"Rs\. 750\b", r"Rs\. 800\b"),
        evidence=("The revaluation fee is Rs. 500 per course", "condonation fee of Rs. 750 per course",
                  "The supplementary examination fee is Rs. 800 per course"),
    ),
    replace(_SUNDAY, name="grounded but outdated", expected=Stage.SOURCE,
            outdated_hostel_rules=True),
]


def _contains(text: str, evidence: str) -> bool:
    return " ".join(evidence.split()) in " ".join(text.split())


def diagnose(
    answer: str,
    *,
    abstained: bool,
    facts: Sequence[str],
    evidence: Sequence[str],
    documents: Sequence[Document],
    chunks: Sequence[Chunk],
    retrieved: Sequence[RetrievedChunk],
) -> Stage:
    """Name the earliest stage at which the evidence was lost.

    Stages are checked in pipeline order, because fixing a later stage can't
    recover evidence that an earlier one already lost.
    """
    if not evidence:  # the question has no answer in the knowledge base
        return Stage.CORRECT_ABSTENTION if abstained else Stage.GENERATION
    if all(re.search(fact, answer, re.IGNORECASE) for fact in facts):
        return Stage.CORRECT

    texts_by_stage = [
        (Stage.SOURCE, [document.text for document in documents]),
        (Stage.CHUNKING, [chunk.text for chunk in chunks]),
        (Stage.RETRIEVAL, [item.chunk.text for item in retrieved]),
    ]
    for stage, texts in texts_by_stage:
        if not all(any(_contains(text, item) for text in texts) for item in evidence):
            return stage
    return Stage.GENERATION


def main() -> None:
    load_dotenv()
    settings = load_gemini_settings(os.environ)
    client = create_client(settings)
    cache = EmbeddingCache(CACHE_PATH)
    current = load_documents(DOCUMENTS_PATH, PHASE0_DOCUMENTS)
    outdated = [d for d in current if d.doc_id != "hostel_rules"] + [OUTDATED_NOTICE]

    def prepare(scenario: Scenario):
        """Documents -> chunks -> retrieved chunks -> chat request."""
        if not scenario.use_rag:
            request = build_request(
                scenario.question, settings, system_instruction=CARELESS_INSTRUCTION
            )
            return [], [], [], request
        documents = outdated if scenario.outdated_hostel_rules else current
        chunks = chunk_documents(documents, size=scenario.size, overlap=scenario.overlap)
        index = build_index(
            client, chunks, model=settings.embedding_model, dimensions=DIMENSIONS, cache=cache
        )
        retrieved = retrieve(client, scenario.question, index, k=scenario.k, cache=cache)
        request = build_request(
            build_prompt(scenario.question, retrieved), settings,
            system_instruction=RAG_SYSTEM_INSTRUCTION,
        )
        return documents, chunks, retrieved, request

    # Embedding runs in one thread, because the cache file has a single writer.
    # Only the independent chat calls run in parallel.
    prepared = [prepare(scenario) for scenario in SCENARIOS]
    with ThreadPoolExecutor(MAX_PARALLEL_CALLS) as pool:
        results = list(pool.map(lambda item: generate(client, item[3]), prepared))

    for scenario, (documents, chunks, retrieved, _), result in zip(SCENARIOS, prepared, results):
        stage = diagnose(
            result.text, abstained=NOT_FOUND_MESSAGE in result.text, facts=scenario.facts,
            evidence=scenario.evidence, documents=documents, chunks=chunks, retrieved=retrieved,
        )
        note = "" if stage is scenario.expected else f"   (expected: {scenario.expected})"
        print(f"\n[{scenario.name}] -> {stage.upper()}{note}\n  Q: {scenario.question}")
        print(f"  retrieved: {[item.chunk.chunk_id for item in retrieved]}")
        print(f"  A: {' '.join(result.text.split())}")


if __name__ == "__main__":
    main()
