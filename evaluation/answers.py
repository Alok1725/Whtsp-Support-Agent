"""Ask the bot's real workflow the labelled questions and grade its replies.

    python -m evaluation.answers              # development half, first run
    python -m evaluation.answers --run 2      # again: the model doesn't always say the same
    python -m evaluation.answers --search vector                    # the bot until 4.3
    python -m evaluation.answers --search vector --questions practice --prompt ab   # prompts (4.2b)
    python -m evaluation.answers --search vector --questions check --passages 5     # five, not three (4.2b)

Sends no messages and creates no cases. Costs one embedding and one or two chat calls
per question. Every reply is saved at once, so a stopped run continues where it was,
and a finished one is only shown again.
"""

import argparse
import asyncio
import hashlib
import json
import statistics
import sys
import time
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings
from app.database.engine import create_database_engine
from app.main import create_llm
from app.rag.documents import load_documents
from app.rag.prompt import SYSTEM_INSTRUCTION
from app.rag.retrieval import Passage
from app.rag.retriever import TOP_K, Retriever
from app.services.replies import Reply, Responder
from app.workflow.graph import PassageFinder, Workflow
from evaluation.grading import (
    ANSWER_QUESTIONS_FILE,
    IMPROVEMENT_QUESTIONS_FILE,
    AnswerQuestion,
    grade,
    load_answer_questions,
)
from evaluation.metrics import evidence_ranks
from evaluation.prompts import VERSIONS, WithInstruction
from evaluation.retrieval import NotIngested, check_documents
from scripts.ingest import DOCUMENTS

RESULTS = Path(__file__).with_name("results")
SECONDS_PER_CALL = 4.5  # The free quota allows 15 chat calls a minute.
QUOTA_USED_UP = 429

Row = dict[str, Any]


class OtherExperiment(Exception):
    """The file holds results of other questions or settings."""


class TimedRetriever:
    """Measures the search, including the embedding of the question."""

    def __init__(self, retriever: PassageFinder) -> None:
        self._retriever = retriever
        self.last_ms = 0

    async def find(self, question: str, earlier: Sequence[str] = ()) -> list[Passage]:
        started = time.perf_counter()
        try:
            return await self._retriever.find(question, earlier)
        finally:
            self.last_ms = round((time.perf_counter() - started) * 1000)


async def run_questions(
    bot: Responder,
    questions: Sequence[AnswerQuestion],
    path: Path,
    setup: dict[str, Any],
    *,
    seconds_per_call: float = SECONDS_PER_CALL,
    timed: TimedRetriever | None = None,
) -> list[Row]:
    """One row per question. Stops early if the quota is used up."""
    rows: dict[str, Row] = {}
    if path.exists():
        saved = json.loads(path.read_text(encoding="utf-8"))
        if saved["setup"] != setup:
            raise OtherExperiment(f"{path.name} belongs to another setup: {saved['setup']}")
        rows = {row["id"]: row for row in saved["results"]}

    for question in questions:
        before = rows.get(question.id)
        if before and before["grade"] != "error":
            continue
        started = time.perf_counter()
        reply = await bot.reply("text", question.question)
        row = _row(question, reply)
        row["errors"] = before["errors"] + 1 if before else 0
        row["search_ms"] = timed.last_ms if timed and row["attempts"] else None
        rows[question.id] = row
        path.parent.mkdir(parents=True, exist_ok=True)
        content = {"setup": setup, "results": list(rows.values())}
        text = json.dumps(content, indent=1, ensure_ascii=False) + "\n"
        path.write_text(text, encoding="utf-8", newline="\n")
        if row["error_code"] == QUOTA_USED_UP:
            break
        pause = row["attempts"] * seconds_per_call - (time.perf_counter() - started)
        await asyncio.sleep(max(0, pause))
    return list(rows.values())


def _row(question: AnswerQuestion, reply: Reply | None) -> Row:
    graded = grade(question, reply)
    answer = reply.answer if reply else None
    passages = answer.passages if answer else []
    generations = answer.generations if answer else []
    sources_ok = None
    if graded.outcome == "answer" and question.evidence and question.type != "ambiguous":
        named = {p.source_key for p in passages if p.title in answer.verdict.sources}
        sources_ok = {document for document, _ in question.evidence} <= named
    return {
        "id": question.id,
        "type": question.type,
        "question": question.question,
        "behaviour": list(question.behaviour),
        "grade": graded.grade,
        "outcome": graded.outcome,
        "facts": len(question.facts),
        "facts_found": graded.found,
        "missing": list(graded.missing),
        "wrong": list(graded.wrong),
        "reply": answer.verdict.text if answer else reply.text if reply else None,
        "result": answer.verdict.result if answer else None,
        "problem": answer.verdict.problem if answer else None,
        "quotes": [item["quote"] for item in answer.verdict.evidence] if answer else [],
        "sources": answer.verdict.sources if answer else [],
        "sources_ok": sources_ok,
        "passages": [f"{p.source_key}#{p.chunk_index}" for p in passages],
        "evidence_ranks": evidence_ranks(
            [(p.source_key, p.text) for p in passages], question.evidence
        ),
        "attempts": len(generations),
        "input_tokens": sum(item.input_tokens for item in generations),
        "output_tokens": sum(item.output_tokens + item.thought_tokens for item in generations),
        "duration_ms": reply.duration_ms if reply else 0,
        "error_code": reply.failure.code if reply and reply.failure else None,
    }


def report(rows: Sequence[Row]) -> str:
    grades = ["correct", "incomplete", "wrong", "false_answer", "false_refusal", "wrong_route", "error"]
    lines = ["".join([f"{'type':<17}{'n':>3}", *(f"{name:>15}" for name in grades)])]
    for kind in [*dict.fromkeys(row["type"] for row in rows), "all"]:
        counts = Counter(row["grade"] for row in rows if kind in (row["type"], "all"))
        cells = "".join(f"{counts[name] or '-':>15}" for name in grades)
        lines.append(f"{kind:<17}{counts.total():>3}{cells}")

    right = sum(row["grade"] == "correct" for row in rows)
    must_refuse = [row for row in rows if row["behaviour"] == ["refuse"]]
    must_answer = [row for row in rows if row["behaviour"] == ["answer"]]
    answered = [row for row in must_answer if row["outcome"] == "answer"]
    false_answers = sum(row["grade"] == "false_answer" for row in must_refuse)
    false_refusals = sum(row["grade"] == "false_refusal" for row in must_answer)
    facts = sum(row["facts"] for row in must_answer)
    lines += [
        f"\n{right} of {len(rows)} correct",
        f"false answers: {false_answers} of {len(must_refuse)} questions that need a refusal",
        f"false refusals: {false_refusals} of {len(must_answer)} questions that need an answer",
        f"required facts given: {sum(r['facts_found'] for r in must_answer)} of {facts}",
        f"right source named: {sum(bool(r['sources_ok']) for r in answered)} of {len(answered)} answers",
    ]
    if used := [row for row in rows if row["attempts"]]:
        times = sorted(row["duration_ms"] for row in used)
        searches = [row["search_ms"] for row in used if row["search_ms"] is not None]
        lines += [
            f"time per reply: median {statistics.median(times) / 1000:.1f} s, "
            f"90% within {times[max(0, -(-9 * len(times) // 10) - 1)] / 1000:.1f} s, "
            f"longest {times[-1] / 1000:.1f} s",
            f"search with embedding: median {statistics.median(searches):.0f} ms" if searches else "",
            f"tokens per reply: {statistics.mean(r['input_tokens'] for r in used):.0f} in, "
            f"{statistics.mean(r['output_tokens'] for r in used):.0f} out",
            f"second attempts: {sum(r['attempts'] > 1 for r in used)}, "
            f"errors: {sum(r['errors'] + (r['grade'] == 'error') for r in rows)}",
        ]
    lines.append("\nNot correct:")
    for row in rows:
        if row["grade"] == "correct":
            continue
        cause = ""
        if row["grade"] in ("incomplete", "wrong", "false_refusal") and row["type"] != "ambiguous":
            cause = " (search: evidence missing)" if None in row["evidence_ranks"] else " (evidence was there)"
        lines.append(f"  {row['id']}: {row['grade']}{cause}\n    Q {row['question']}\n    A {row['reply']}")
        if row["missing"] or row["wrong"]:
            lines.append(f"    missing {row['missing']} wrong {row['wrong']}")
    return "\n".join(line for line in lines if line)


def differences(first: Sequence[Row], second: Sequence[Row]) -> list[str]:
    """Questions that got another grade in the second run."""
    grades = {row["id"]: row["grade"] for row in first}
    return [
        f"{row['id']}: {grades[row['id']]} -> {row['grade']}"
        for row in second
        if row["id"] in grades and grades[row["id"]] != row["grade"]
    ]


def prompt_label(instruction: str) -> str:
    return hashlib.sha256(instruction.encode()).hexdigest()[:12]


def file_name(
    split: str, number: int, prompt: str | None, passages: int = 3, search: str = "vector"
) -> str:
    """`prompt` is None for the bot's own. Results with three passages came first."""
    version = ("" if prompt is None else f"-prompt-{prompt}") + ("" if passages == 3 else f"-top{passages}")
    return f"answers-{search}-{split}{version}-{number}.json"


async def main(
    split: str, number: int, prompt: str | None = None, passages: int = TOP_K, search: str = "hybrid"
) -> int:
    settings = Settings()
    llm = create_llm(settings)
    if llm is None or settings.database_url is None:
        print("Set GEMINI_API_KEY and POSTGRES_PASSWORD in .env first.", file=sys.stderr)
        return 1
    engine = create_database_engine(settings.database_url)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    file = ANSWER_QUESTIONS_FILE if split in ("dev", "test") else IMPROVEMENT_QUESTIONS_FILE
    questions = [question for question in load_answer_questions(file) if question.split == split]
    instruction = SYSTEM_INSTRUCTION if prompt is None else VERSIONS[prompt]
    setup = {
        "search": search,
        "top_k": passages,
        "split": split,
        "chat_model": llm.chat_model,
        "embedding_model": llm.embedding_model,
        "questions": hashlib.sha256(file.read_bytes()).hexdigest()[:12],
        "prompt": prompt_label(instruction),
    }
    timed = TimedRetriever(Retriever(sessions, llm, top_k=passages, hybrid=search == "hybrid"))
    path = RESULTS / file_name(split, number, prompt, passages, search)
    bot = Workflow(WithInstruction(llm, instruction), timed)
    try:
        await check_documents(sessions, llm, load_documents(DOCUMENTS))
        rows = await run_questions(bot, questions, path, setup, timed=timed)
    except (NotIngested, OtherExperiment) as error:
        print(error, file=sys.stderr)
        return 1
    finally:
        await llm.close()
        await engine.dispose()
    print(f"{path.name}: {len(rows)} of {len(questions)} questions\n\n{report(rows)}")
    first = RESULTS / file_name(split, 1, prompt, passages, search)
    if number > 1 and first.exists():
        before = json.loads(first.read_text(encoding="utf-8"))["results"]
        print(f"\nOther grade than in run 1: {differences(before, rows) or 'none'}")
    return 0 if len(rows) == len(questions) else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Grade the bot's replies.")
    parser.add_argument("--run", type=int, default=1, help="a number for repeated runs")
    parser.add_argument("--final", action="store_true", help="the test half: only for Milestone 4.3")
    parser.add_argument("--questions", choices=["dev", "practice", "check"], default="dev")
    parser.add_argument("--prompt", choices=list(VERSIONS), help="instead of the bot's own")
    parser.add_argument("--passages", type=int, default=TOP_K, help="given to the model")
    parser.add_argument("--search", choices=["hybrid", "vector"], default="hybrid", help="the bot uses hybrid since 4.3")
    arguments = parser.parse_args()
    sys.exit(asyncio.run(main(
        "test" if arguments.final else arguments.questions,
        arguments.run, arguments.prompt, arguments.passages, arguments.search,
    )))
