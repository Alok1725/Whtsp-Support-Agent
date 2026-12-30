"""Score the bot's real search on the labelled questions.

    python -m evaluation.retrieval                          # vector search, development half
    python -m evaluation.retrieval --search keyword         # full-text search
    python -m evaluation.retrieval --search hybrid          # both, fused
    python -m evaluation.retrieval --final                  # test half: used for the decision in 3.3

Needs the database and ingested documents. Costs one embedding per question the
first time; later runs are free. Makes no chat calls.
"""

import argparse
import asyncio
import hashlib
import json
import sys
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.database.engine import create_database_engine
from app.database.models import EMBEDDING_DIMENSIONS, Chunk, Document
from app.llm.base import LanguageModel, LLMError
from app.main import create_llm
from app.rag.documents import SourceDocument, load_documents
from app.rag.fusion import hybrid_search
from app.rag.ingestion import content_hash
from app.rag.keywords import keyword_search
from app.rag.retrieval import Passage, search
from evaluation.metrics import Result, evidence_ranks, mean
from evaluation.questions import Question, load_questions
from scripts.ingest import DOCUMENTS

CACHE = Path(__file__).resolve().parents[1] / ".cache" / "query_vectors.json"
DEPTH = 10  # Chunks looked at per question. The bot itself uses the first 5.

Search = Callable[[str], Awaitable[list[Passage]]]


class NotIngested(Exception):
    """The database doesn't hold the current documents, so scores would mean nothing."""


@dataclass(frozen=True)
class Outcome:
    question: Question
    ranks: list[int | None]
    best_score: float | None  # None: the search returned nothing.


class QueryCache:
    """Question vectors in a JSON file, so that repeated runs cost no quota."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._vectors: dict[str, list[float]] = (
            json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        )

    async def vector(self, llm: LanguageModel, question: str) -> list[float]:
        name = f"{llm.embedding_model}|{EMBEDDING_DIMENSIONS}|{question}"
        key = hashlib.sha256(name.encode()).hexdigest()
        if key not in self._vectors:
            [self._vectors[key]] = await llm.embed_queries([question])
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self._vectors), encoding="utf-8")
        return self._vectors[key]


def vector_search(
    sessions: async_sessionmaker[AsyncSession], llm: LanguageModel, cache: QueryCache
) -> Search:
    """The search the bot used until 4.3, and still uses for follow-ups."""

    async def run(question: str) -> list[Passage]:
        vector = await cache.vector(llm, question)
        async with sessions() as session:
            return await search(session, vector, model=llm.embedding_model, limit=DEPTH)

    return run


def keyword_searcher(sessions: async_sessionmaker[AsyncSession]) -> Search:
    """PostgreSQL full-text search. The bot uses it only together with vector search."""

    async def run(question: str) -> list[Passage]:
        async with sessions() as session:
            return await keyword_search(session, question, limit=DEPTH)

    return run


def hybrid_searcher(
    sessions: async_sessionmaker[AsyncSession], llm: LanguageModel, cache: QueryCache
) -> Search:
    """Both searches, fused by rank: what the bot uses since 4.3."""

    async def run(question: str) -> list[Passage]:
        vector = await cache.vector(llm, question)
        async with sessions() as session:
            return await hybrid_search(
                session, vector, question, model=llm.embedding_model, limit=DEPTH
            )

    return run


async def check_documents(
    sessions: async_sessionmaker[AsyncSession], llm: LanguageModel, documents: list[SourceDocument]
) -> None:
    """A missing document would make the search look better than it is."""
    async with sessions() as session:
        rows = await session.execute(select(Document.source_key, Document.content_hash))
        stored = {key: value for key, value in rows}
    if stored != {d.source_key: content_hash(d, llm.embedding_model) for d in documents}:
        raise NotIngested("The database differs from the documents. Run python -m scripts.ingest.")


async def evaluate(
    sessions: async_sessionmaker[AsyncSession], find: Search, questions: Sequence[Question]
) -> list[Outcome]:
    async with sessions() as session:
        rows = await session.execute(
            select(Document.source_key, Chunk.content).join(Chunk, Chunk.document_id == Document.id)
        )
        stored = [(key, text) for key, text in rows]
    for question in questions:
        if None in evidence_ranks(stored, question.evidence):
            raise NotIngested(f"No stored chunk holds the evidence of {question.id}.")

    outcomes = []
    for question in questions:
        passages = await find(question.question)
        ranks = evidence_ranks([(p.source_key, p.text) for p in passages], question.evidence)
        outcomes.append(Outcome(question, ranks, passages[0].score if passages else None))
    return outcomes


def answerable_below_limit(outcomes: Sequence[Outcome]) -> tuple[float, int]:
    """The lowest score limit that refuses every question without an answer, and
    how many answerable questions it would refuse too."""
    limit = max(o.best_score or 0.0 for o in outcomes if not o.question.evidence)
    return limit, sum((o.best_score or 0.0) <= limit for o in outcomes if o.question.evidence)


def report(outcomes: Sequence[Outcome]) -> str:
    answerable = [o for o in outcomes if o.question.evidence]
    types = list(dict.fromkeys(o.question.type for o in answerable))
    lines = [f"{'type':<15}{'n':>3}{'Hit@1':>8}{'Hit@3':>8}{'Hit@5':>8}{'Recall@3':>10}{'MRR@10':>8}"]
    for name in [*types, "all"]:
        results = [Result(o.ranks) for o in answerable if name in (o.question.type, "all")]
        hits = "".join(f"{sum(r.hit(k) for r in results):>5.0f}/{len(results):<2}" for k in (1, 3, 5))
        recall = mean([r.recall(3) for r in results])
        mrr = mean([r.reciprocal_rank() for r in results])
        lines.append(f"{name:<15}{len(results):>3}{hits}{recall:>10.2f}{mrr:>8.2f}")
    lines.append("\nEvidence not completely in the first 3 (place of each piece):")
    for outcome in answerable:
        if Result(outcome.ranks).recall(3) < 1:
            lines.append(f"  {outcome.question.id:<17}{outcome.ranks} {outcome.question.question}")
    empty = [o for o in outcomes if o.best_score is None]
    without = sum(not o.question.evidence for o in empty)
    lines.append(
        f"\nNo result at all: {len(empty) - without} of {len(answerable)} answerable, "
        f"{without} of {len(outcomes) - len(answerable)} without an answer"
    )
    lines.append("\nBest score per question, lowest first:")
    for outcome in sorted(outcomes, key=lambda o: o.best_score or 0.0):
        mark = "" if outcome.question.evidence else "NO ANSWER "
        lines.append(f"  {outcome.best_score or 0.0:.3f} {mark}{outcome.question.question}")
    if len(answerable) < len(outcomes):
        limit, refused = answerable_below_limit(outcomes)
        lines.append(
            f"\nA score limit that refuses every question without an answer ({limit:.3f}) "
            f"would also refuse {refused} of {len(answerable)} answerable ones."
        )
    return "\n".join(lines)


async def run(split: str, name: str) -> int:
    settings = Settings()
    llm = create_llm(settings)
    if llm is None or settings.database_url is None:
        print("Set GEMINI_API_KEY and POSTGRES_PASSWORD in .env first.", file=sys.stderr)
        return 1
    engine = create_database_engine(settings.database_url)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    questions = [question for question in load_questions() if question.split == split]
    try:
        await check_documents(sessions, llm, load_documents(DOCUMENTS))
        cache = QueryCache(CACHE)
        searches: dict[str, Search] = {
            "vector": vector_search(sessions, llm, cache),
            "keyword": keyword_searcher(sessions),
            "hybrid": hybrid_searcher(sessions, llm, cache),
        }
        outcomes = await evaluate(sessions, searches[name], questions)
    except (LLMError, NotIngested) as error:
        print(error, file=sys.stderr)
        return 1
    finally:
        await llm.close()
        await engine.dispose()
    print(f"Search: {name}, {split} questions\n\n{report(outcomes)}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Score the search on the labelled questions.")
    parser.add_argument("--final", action="store_true", help="use the test half (no longer unseen: it decided Milestone 3.3)")
    parser.add_argument("--search", default="vector", choices=["vector", "keyword", "hybrid"])
    arguments = parser.parse_args()
    sys.exit(asyncio.run(run("test" if arguments.final else "dev", arguments.search)))
