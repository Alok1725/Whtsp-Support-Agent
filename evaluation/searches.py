"""Compare vector, full-text and hybrid search by the bot's replies (Milestone 4.3).

    python -m evaluation.searches ask       # both runs; continues where it stopped
    python -m evaluation.searches judge     # an LLM flags suspicious replies
    python -m evaluation.searches review    # a person decides about the flagged ones
    python -m evaluation.searches report    # tables, JSON, CSV and docs/EVALUATION.md

The 40 questions were held back until now. Everything below was fixed on 2026-12-29,
before the first of them was asked.

Versions: the bot of that day (vector search, five passages), hybrid and full-text search with
five passages, and vector search with three, to test the close decision of 4.2b again.

Decision: another version replaces today's only if it has fewer wrong replies in both runs,
at least three fewer in total, no more false answers and no more false refusals. If
several do, the one with the fewest wrong replies. Otherwise nothing changes.
Result: hybrid search met the rule, and the bot uses it since then (ADR-021). The reason was
mostly our own check of quotes, not better passages: see docs/EVALUATION.md.

Wrong: the rules of 4.1 don't call the reply correct, or the person finds something wrong.
The judge only flags. The person grades all flagged replies that the rules accept, mixed
with as many others (10 to 15), taken in turn from the four versions.

To save quota, versions that find the same passages share one reply per run, and the same
reply to a question is judged once.
"""

import argparse
import asyncio
import csv
import hashlib
import json
import statistics
import sys
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.database.engine import create_database_engine
from app.llm.base import Generation, LanguageModel
from app.main import create_llm
from app.rag.documents import load_documents
from app.rag.keywords import keyword_search
from app.rag.prompt import SYSTEM_INSTRUCTION
from app.rag.retrieval import Passage
from app.rag.retriever import Retriever
from app.workflow.graph import PassageFinder, Workflow
from evaluation.answers import (
    QUOTA_USED_UP, SECONDS_PER_CALL, OtherExperiment, Row, TimedRetriever, _row, prompt_label,
)
from evaluation.compare import Missing, _shuffled
from evaluation.grading import ANSWER_QUESTIONS_FILE, AnswerQuestion, load_answer_questions
from evaluation.human import NotFinished, ask_person, load_grades
from evaluation.judge import (
    GROQ, PROVIDERS, JudgeClient, JudgeError, Provider, judge_cases, make_setup, ready,
    result_file,
)
from evaluation.judging import CRITERIA, RESULTS, Case, Grades, is_bad, passage_texts, rules_find
from evaluation.metrics import Result, mean, sign_test, wilson
from evaluation.retrieval import NotIngested, check_documents
from scripts.ingest import DOCUMENTS

RUNS = (1, 2)
PARALLEL = 3  # Questions at once. The pace keeps to the quota; this only hides slow replies.
FEWEST_OTHERS, MOST_OTHERS = 10, 15
REVIEW_FILE = RESULTS / "human-grades-searches.json"
REPORT = Path(__file__).resolve().parents[1] / "docs" / "EVALUATION.md"


@dataclass(frozen=True)
class Version:
    name: str
    search: str
    passages: int
    label: str


VERSIONS = (
    Version("vector-5", "vector", 5, "Vector, 5 passages (the bot before)"),
    Version("hybrid-5", "hybrid", 5, "Hybrid, 5 passages"),
    Version("keyword-5", "keyword", 5, "Full-text, 5 passages"),
    Version("vector-3", "vector", 3, "Vector, 3 passages"),
)

Answers = Mapping[tuple[str, int], Sequence[Row]]  # By version and run.
Reply = tuple[str, str]  # Question and text. The same words get the same grade.


# --- Asking ----------------------------------------------------------------------


class KeywordRetriever:
    """Full-text search alone, in the place of the bot's own search."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession], limit: int) -> None:
        self._sessions, self._limit = sessions, limit

    async def find(self, question: str, earlier: Sequence[str] = ()) -> list[Passage]:
        async with self._sessions() as session:
            return await keyword_search(session, question, limit=self._limit)


def finder(
    version: Version, sessions: async_sessionmaker[AsyncSession], llm: LanguageModel
) -> PassageFinder:
    if version.search == "keyword":
        return KeywordRetriever(sessions, version.passages)
    return Retriever(sessions, llm, top_k=version.passages, hybrid=version.search == "hybrid")


class Shared:
    """The language model for one question in one run: the same request is sent only once.

    So versions with the same passages get the same reply, and chance can't make a
    difference between them. `saved_ms` is the time that the first request took.
    """

    def __init__(self, llm: LanguageModel) -> None:
        self._llm = llm
        self._done: dict[Any, tuple[Any, int]] = {}
        self.chat_model, self.embedding_model = llm.chat_model, llm.embedding_model
        self.start()

    def start(self) -> None:
        """Before each version."""
        self.calls = self.saved_ms = self.saved_search_ms = 0

    async def generate(
        self, system_instruction: str, prompt: str, *, schema: dict[str, Any]
    ) -> Generation:
        key = (system_instruction, prompt)
        if key in self._done:
            generation, took = self._done[key]
            self.saved_ms += took
            return generation
        self.calls += 1
        started = time.perf_counter()
        generation = await self._llm.generate(system_instruction, prompt, schema=schema)
        self._done[key] = generation, round((time.perf_counter() - started) * 1000)
        return generation

    async def embed_queries(self, questions: Sequence[str]) -> list[list[float]]:
        key = tuple(questions)
        if key in self._done:
            vectors, took = self._done[key]
            self.saved_ms += took
            self.saved_search_ms += took
            return vectors
        started = time.perf_counter()
        vectors = await self._llm.embed_queries(questions)
        self._done[key] = vectors, round((time.perf_counter() - started) * 1000)
        return vectors

    async def embed_documents(self, passages: Sequence[tuple[str, str]]) -> list[list[float]]:
        return await self._llm.embed_documents(passages)

    async def close(self) -> None:
        await self._llm.close()


class Pace:
    """Keeps to the calls per minute, whoever makes them."""

    def __init__(
        self,
        seconds: float,
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._seconds, self._sleep, self._clock = seconds, sleep, clock
        self._next = 0.0

    async def turn(self) -> None:
        now = self._clock()
        slot = max(now, self._next)
        self._next = slot + self._seconds  # Assumes one call.
        await self._sleep(slot - now)

    def used(self, calls: int) -> None:
        self._next += (calls - 1) * self._seconds


def order(place: int, run: int) -> tuple[Version, ...]:
    """Another version first for each question, so that the time of day favours none."""
    first = (place + run) % len(VERSIONS)
    return VERSIONS[first:] + VERSIONS[:first]


def answers_file(version: Version, run: int) -> Path:
    depth = "" if version.passages == 3 else f"-top{version.passages}"
    return RESULTS / f"answers-{version.search}-test{depth}-{run}.json"


async def ask(
    llm: LanguageModel,
    questions: Sequence[AnswerQuestion],
    run: int,
    find: Callable[[Version, LanguageModel], PassageFinder],
    paths: Mapping[str, Path],
    setups: Mapping[str, dict[str, Any]],
    *,
    pace: Pace,
) -> dict[str, list[Row]]:
    """Every question to all versions, one after the other. Each reply is saved at once."""
    rows: dict[str, dict[str, Row]] = {version.name: {} for version in VERSIONS}
    for name, path in paths.items():
        if path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            if saved["setup"] != setups[name]:
                raise OtherExperiment(f"{path.name} belongs to another setup: {saved['setup']}")
            rows[name] = {row["id"]: row for row in saved["results"]}

    def is_open(version: Version, question: AnswerQuestion) -> bool:
        row = rows[version.name].get(question.id)
        return row is None or row["grade"] == "error"

    def finished(name: str) -> list[Row]:
        return [rows[name][q.id] for q in questions if q.id in rows[name]]

    waiting = [
        (place, question) for place, question in enumerate(questions)
        if any(is_open(version, question) for version in VERSIONS)
    ]
    stopped = False

    async def work() -> None:
        nonlocal stopped
        while waiting and not stopped:
            place, question = waiting.pop(0)
            shared = Shared(llm)
            for version in order(place, run):
                if stopped or not is_open(version, question):
                    continue
                await pace.turn()
                if stopped:  # Meanwhile, by another question.
                    return
                shared.start()
                timed = TimedRetriever(find(version, shared))
                reply = await Workflow(shared, timed).reply("text", question.question)
                pace.used(shared.calls)
                before = rows[version.name].get(question.id)
                row = _row(question, reply)
                row["duration_ms"] += shared.saved_ms
                searched = row["attempts"] > 0
                row["search_ms"] = timed.last_ms + shared.saved_search_ms if searched else None
                row["shared"] = searched and shared.calls == 0
                row["errors"] = before["errors"] + 1 if before else 0
                rows[version.name][question.id] = row
                path = paths[version.name]
                path.parent.mkdir(parents=True, exist_ok=True)
                content = {"setup": setups[version.name], "results": finished(version.name)}
                text = json.dumps(content, indent=1, ensure_ascii=False) + "\n"
                path.write_text(text, encoding="utf-8", newline="\n")
                if row["error_code"] == QUOTA_USED_UP:
                    stopped = True

    await asyncio.gather(*(work() for _ in range(PARALLEL)))
    return {version.name: finished(version.name) for version in VERSIONS}


# --- Judging and choosing ----------------------------------------------------------


def questions_by_id() -> dict[str, AnswerQuestion]:
    return {question.id: question for question in load_answer_questions()}


def _reply(row: Row) -> Reply:
    return row["id"], row["reply"]


def _case_id(reply: Reply) -> str:
    return f"{reply[0]}/{hashlib.sha256(repr(reply).encode()).hexdigest()[:8]}"


def different_replies(answers: Answers) -> list[Case]:
    """Each different answer once, with the passages of the first version that gave it."""
    questions = questions_by_id()
    found: dict[Reply, Case] = {}
    for version in VERSIONS:
        for run in RUNS:
            for row in answers[version.name, run]:
                if row["outcome"] == "answer" and _reply(row) not in found:
                    found[_reply(row)] = Case(
                        _case_id(_reply(row)), questions[row["id"]], row["reply"],
                        tuple(row["passages"]), "real", "rest",
                    )
    return list(found.values())


def to_review(answers: Answers, judged: Mapping[str, Grades]) -> list[Case]:
    """What the person grades, in an order that says nothing about the reason."""
    cases = {(c.question.id, c.reply): c for c in different_replies(answers) if not rules_find(c)}
    for case in cases.values():
        if case.id not in judged:
            raise Missing(f"{case.question.id} has no verdict. Run judge first.")
    chosen = [case for case in cases.values() if is_bad(judged[case.id])]
    wanted = len(chosen) + min(max(len(chosen), FEWEST_OTHERS), MOST_OTHERS)
    taken = {case.id for case in chosen}
    waiting = []
    for version in VERSIONS:
        own = {_reply(row) for run in RUNS for row in answers[version.name, run]}
        waiting.append(sorted((c for key, c in cases.items() if key in own), key=_shuffled))
    while len(chosen) < wanted and any(waiting):
        for replies in waiting:
            case = next((c for c in replies if c.id not in taken), None)
            if case is None:
                replies.clear()
            elif len(chosen) < wanted:
                taken.add(case.id)
                chosen.append(case)
    return sorted(chosen, key=_shuffled)


def final_grades(
    answers: Answers, judged: Mapping[str, Grades], person: Mapping[str, Grades]
) -> dict[Reply, Grades]:
    """The person's grade, otherwise the judge's. A flag that nobody looked at is left out,
    unless the rules reject the reply anyway."""
    found = {}
    for case in different_replies(answers):
        if case.id in person:
            found[case.question.id, case.reply] = person[case.id]
        elif case.id in judged and (not is_bad(judged[case.id]) or rules_find(case)):
            found[case.question.id, case.reply] = judged[case.id]
    return found


def is_wrong(row: Row, grades: Mapping[Reply, Grades]) -> bool:
    if row["grade"] != "correct":
        return True
    if row["outcome"] != "answer":
        return False
    if _reply(row) not in grades:
        raise Missing(f"{row['id']} has no final grade. Run judge, then review.")
    return is_bad(grades[_reply(row)])


# --- The result --------------------------------------------------------------------


@dataclass(frozen=True)
class Summary:
    """One version over both runs."""

    wrong: tuple[list[str], list[str]]  # Question ids, per run.
    false_answers: int
    false_refusals: int
    # Exact.
    questions: int = 0
    correct_by_rules: tuple[int, int] = (0, 0)
    right_twice: int = 0
    hit: float = 0.0
    recall: float = 0.0
    reciprocal_rank: float = 0.0
    facts_found: int = 0
    facts: int = 0
    escalated: int = 0
    should_escalate: int = 0
    median_s: float = 0.0
    p90_s: float = 0.0
    longest_s: float = 0.0
    over_20_s: int = 0
    search_ms: float = 0.0
    tokens: float = 0.0
    second_attempts: int = 0
    errors: int = 0
    model_replies: int = 0
    # Judged by the LLM or the person.
    replies: int = 0
    grounded: int = 0
    correct: int = 0
    complete: int = 0

    @property
    def total(self) -> int:
        return sum(map(len, self.wrong))


def summarise(
    first: Sequence[Row], second: Sequence[Row], grades: Mapping[Reply, Grades], passages: int
) -> Summary:
    both = [*first, *second]
    wrong = tuple([row["id"] for row in rows if is_wrong(row, grades)] for rows in (first, second))
    # The search finds the same in both runs. Vague questions have no single right evidence.
    ranks = [Result(r["evidence_ranks"]) for r in first if r["evidence_ranks"] and r["type"] != "ambiguous"]
    used = [row for row in both if row["attempts"]]
    seconds = sorted(row["duration_ms"] / 1000 for row in used)
    must_answer = [row for row in both if row["behaviour"] == ["answer"]]
    human = [row for row in both if row["behaviour"] == ["human"]]
    judged = [grades[_reply(row)] for row in both if row["outcome"] == "answer" and _reply(row) in grades]
    return Summary(
        wrong=(wrong[0], wrong[1]),
        false_answers=sum(row["grade"] == "false_answer" for row in both),
        false_refusals=sum(row["grade"] == "false_refusal" for row in both),
        questions=len(first),
        correct_by_rules=(sum(r["grade"] == "correct" for r in first), sum(r["grade"] == "correct" for r in second)),
        right_twice=len(first) - len({*wrong[0], *wrong[1]}),
        hit=mean([r.hit(passages) for r in ranks]),
        recall=mean([r.recall(passages) for r in ranks]),
        reciprocal_rank=mean([r.reciprocal_rank() for r in ranks]),
        facts_found=sum(row["facts_found"] for row in must_answer),
        facts=sum(row["facts"] for row in must_answer),
        escalated=sum(row["outcome"] == "human" for row in human),
        should_escalate=len(human),
        median_s=statistics.median(seconds),
        p90_s=seconds[-(-9 * len(seconds) // 10) - 1],
        longest_s=seconds[-1],
        over_20_s=sum(value > 20 for value in seconds),
        search_ms=statistics.median(row["search_ms"] for row in used),
        tokens=mean([row["input_tokens"] + row["output_tokens"] for row in used]),
        second_attempts=sum(row["attempts"] > 1 for row in used),
        errors=sum(row["errors"] for row in both),
        model_replies=len(used),
        replies=len(judged),
        **{name: sum(grade[name] for grade in judged) for name in CRITERIA},
    )


def decide(today: Summary, other: Summary) -> tuple[bool, list[str]]:
    """The rule at the top of this file, and what speaks against the other version."""
    against = []
    runs = list(zip(today.wrong, other.wrong, strict=True))
    if not all(len(new) < len(old) for old, new in runs):
        against.append("not fewer wrong replies in both runs")
    if today.total - other.total < 3:
        against.append(f"wrong replies: {other.total} against {today.total}, not at least 3 fewer")
    if other.false_answers > today.false_answers:
        against.append("more false answers")
    if other.false_refusals > today.false_refusals:
        against.append("more false refusals")
    return not against, against


def question_wins(today: Summary, other: Summary) -> tuple[int, int]:
    """Questions on which the other version was wrong less often, and more often."""
    old, new = ([*s.wrong[0], *s.wrong[1]] for s in (today, other))
    names = {*old, *new}
    return (sum(new.count(n) < old.count(n) for n in names),
            sum(new.count(n) > old.count(n) for n in names))


def tables(found: Mapping[str, Summary]) -> str:
    """Markdown."""
    summaries = [found[version.name] for version in VERSIONS]
    head = "| | " + " | ".join(version.label for version in VERSIONS) + " |\n|---|" + "---|" * len(VERSIONS)

    def line(name: str, show: Callable[[Summary], str]) -> str:
        return f"| {name} | " + " | ".join(show(s) for s in summaries) + " |"

    def interval(s: Summary) -> str:
        low, high = wilson(s.right_twice, s.questions)
        return f"{s.right_twice} of {s.questions} ({low:.0%} to {high:.0%})"

    n = summaries[0].questions
    out = [
        "**Result: rules and person together**\n", head,
        line(f"**Wrong replies, of {2 * n}**", lambda s: f"**{s.total}**"),
        line("Run 1, run 2", lambda s: f"{len(s.wrong[0])}, {len(s.wrong[1])}"),
        line("Questions right in both runs (95% interval)", interval),
        "\n**Exact measurements: no LLM and no person involved**\n", head,
        line("Correct by the rules, run 1, run 2", lambda s: f"{s.correct_by_rules[0]}, {s.correct_by_rules[1]}"),
        line("False answers (should have refused)", lambda s: str(s.false_answers)),
        line("False refusals (should have answered)", lambda s: str(s.false_refusals)),
        line("Passed on to a person when asked", lambda s: f"{s.escalated} of {s.should_escalate}"),
        line("Required facts given", lambda s: f"{s.facts_found} of {s.facts}"),
        line("Hit rate: some evidence among the passages", lambda s: f"{s.hit:.2f}"),
        line("Recall: share of the evidence found", lambda s: f"{s.recall:.2f}"),
        line("Mean reciprocal rank", lambda s: f"{s.reciprocal_rank:.2f}"),
        line("Time per reply: median, 90% within, longest", lambda s: f"{s.median_s:.1f}, {s.p90_s:.1f}, {s.longest_s:.1f} s"),
        line("Replies over 20 s", lambda s: f"{s.over_20_s} of {s.model_replies}"),
        line("Search with embedding, median", lambda s: f"{s.search_ms:.0f} ms"),
        line("Tokens per reply", lambda s: f"{s.tokens:.0f}"),
        line("Second attempts, API errors", lambda s: f"{s.second_attempts}, {s.errors}"),
        "\n**Judged: by the LLM, or by the person where they graded**\n", head,
        line("Grounded in the passages", lambda s: f"{s.grounded} of {s.replies}"),
        line("Nothing wrong or misleading", lambda s: f"{s.correct} of {s.replies}"),
        line("Every part addressed", lambda s: f"{s.complete} of {s.replies}"),
    ]
    today = summaries[0]
    out += ["\n**Against the bot before, question by question**\n",
            "| | Better on | Worse on | Sign test, p | Rule |", "|---|---|---|---|---|"]
    for version, s in zip(VERSIONS[1:], summaries[1:], strict=True):
        better, worse = question_wins(today, s)
        changed, against = decide(today, s)
        out.append(f"| {version.label} | {better} | {worse} | {sign_test(better, worse):.2f} | "
                   f"{'met' if changed else 'not met: ' + '; '.join(against)} |")
    return "\n".join(out)


def write_csv(path: Path, answers: Answers, grades: Mapping[Reply, Grades], person: set[Reply]) -> None:
    """One line per reply. With a mark at the start, so that Excel reads it as UTF-8."""
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(["version", "run", "question_id", "type", "outcome", "rules", *CRITERIA, "graded_by",
                         "wrong", "evidence_ranks", "duration_ms", "search_ms", "input_tokens", "output_tokens",
                         "attempts", "errors", "shared", "question", "reply"])
        for version in VERSIONS:
            for run in RUNS:
                for row in answers[version.name, run]:
                    grade = grades.get(_reply(row), {}) if row["outcome"] == "answer" else {}
                    by = "rules" if not grade else "person" if _reply(row) in person else "judge"
                    writer.writerow([
                        version.name, run, row["id"], row["type"], row["outcome"], row["grade"],
                        *(("yes" if grade[name] else "no") if grade else "" for name in CRITERIA), by,
                        "yes" if is_wrong(row, grades) else "no",
                        " ".join(str(rank or "-") for rank in row["evidence_ranks"]),
                        row["duration_ms"], row["search_ms"], row["input_tokens"], row["output_tokens"],
                        row["attempts"], row["errors"], "yes" if row["shared"] else "no",
                        row["question"], row["reply"],
                    ])


START, END = "<!-- numbers -->\n", "\n<!-- /numbers -->"


def fill(document: str, numbers: str) -> str:
    """The report's text is written by hand, its numbers never."""
    if document.count(START) != 1 or document.count(END) != 1:
        raise ValueError("The report has no place for the numbers.")
    return document.split(START)[0] + START + numbers + END + document.split(END)[1]


# --- Commands ----------------------------------------------------------------------


def load_answers() -> dict[tuple[str, int], list[Row]]:
    found = {}
    for version in VERSIONS:
        for run in RUNS:
            path = answers_file(version, run)
            rows = json.loads(path.read_text(encoding="utf-8"))["results"] if path.exists() else []
            if len(rows) < 40 or any(row["grade"] == "error" for row in rows):
                raise Missing(f"{path.name} isn't complete. Run ask first.")
            found[version.name, run] = rows
    return found


def verdicts(provider: Provider) -> dict[str, Row]:
    path = result_file(provider, "searches", 1)
    if not path.exists():
        return {}
    return {row["id"]: row for row in json.loads(path.read_text(encoding="utf-8"))["results"]}


async def ask_all() -> int:
    settings = Settings()
    llm = create_llm(settings)
    if llm is None or settings.database_url is None:
        print("Set GEMINI_API_KEY and POSTGRES_PASSWORD in .env first.", file=sys.stderr)
        return 1
    engine = create_database_engine(settings.database_url)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    questions = [question for question in load_answer_questions() if question.split == "test"]
    setups = {
        version.name: {
            "search": version.search,
            "top_k": version.passages,
            "split": "test",
            "chat_model": llm.chat_model,
            "embedding_model": llm.embedding_model,
            "questions": hashlib.sha256(ANSWER_QUESTIONS_FILE.read_bytes()).hexdigest()[:12],
            "prompt": prompt_label(SYSTEM_INSTRUCTION),
        }
        for version in VERSIONS
    }
    left = 0
    try:
        await check_documents(sessions, llm, load_documents(DOCUMENTS))
        for run in RUNS:
            rows = await ask(
                llm, questions, run, lambda version, shared: finder(version, sessions, shared),
                {version.name: answers_file(version, run) for version in VERSIONS}, setups,
                pace=Pace(SECONDS_PER_CALL),
            )
            for name, found in rows.items():
                failed = sum(row["grade"] == "error" for row in found)
                shared = sum(row["shared"] for row in found)
                left += len(questions) - len(found) + failed
                # No grades: nobody should form an opinion before the person has graded.
                print(f"run {run}  {name:<10} {len(found)} of {len(questions)} asked, "
                      f"{failed} failed, {shared} shared")
            if left:
                break
    except (NotIngested, OtherExperiment) as error:
        print(error, file=sys.stderr)
        return 1
    finally:
        await llm.close()
        await engine.dispose()
    return 1 if left else 0


async def judge(provider: Provider) -> int:
    client = None
    try:
        cases = different_replies(load_answers())
        provider, key = ready(provider)
        client = JudgeClient(key, provider)
        texts = passage_texts(load_documents(DOCUMENTS))
        rows = await judge_cases(
            client, cases, texts, result_file(provider, "searches", 1), make_setup(provider)
        )
    except (Missing, OtherExperiment, JudgeError) as error:
        print(error, file=sys.stderr)
        return 1
    finally:
        if client:
            await client.close()
    print(f"{len(rows)} of {len(cases)} different replies are judged")
    return 0 if len(rows) == len(cases) else 1


def review(provider: Provider) -> int:
    try:
        cases = to_review(load_answers(), verdicts(provider))
        ask_person(cases, REVIEW_FILE, passage_texts(load_documents(DOCUMENTS)))
    except Missing as error:
        print(error, file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. Finished replies are saved.")
    return 0


def report(provider: Provider) -> int:
    try:
        answers = load_answers()
        judged = verdicts(provider)
        cases = to_review(answers, judged)
        person = load_grades(REVIEW_FILE, cases)
    except Missing as error:
        print(error, file=sys.stderr)
        return 1
    except NotFinished:
        print("The person hasn't graded everything yet. Run review.", file=sys.stderr)
        return 1
    grades = final_grades(answers, judged, person)
    found = {
        version.name: summarise(
            answers[version.name, 1], answers[version.name, 2], grades, version.passages
        )
        for version in VERSIONS
    }
    text = tables(found)
    print(text)
    for version in VERSIONS:
        print(f"\n{version.label}")
        for run, ids in enumerate(found[version.name].wrong, start=1):
            print(f"  run {run}: {', '.join(ids) or 'nothing wrong'}")
    summary = {
        name: asdict(s) | {"decision": decide(found["vector-5"], s)[1] if name != "vector-5" else None}
        for name, s in found.items()
    }
    content = json.dumps(summary, indent=1, ensure_ascii=False) + "\n"
    (RESULTS / "searches.json").write_text(content, encoding="utf-8", newline="\n")
    graded = {(case.question.id, case.reply) for case in cases}
    write_csv(RESULTS / "searches.csv", answers, grades, graded)
    if REPORT.exists():
        document = fill(REPORT.read_text(encoding="utf-8"), text)
        REPORT.write_text(document, encoding="utf-8", newline="\n")
    return 0


def main(task: str, provider: Provider) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    if task == "ask":
        return asyncio.run(ask_all())
    if task == "judge":
        return asyncio.run(judge(provider))
    return review(provider) if task == "review" else report(provider)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Compare the searches by the bot's replies.")
    parser.add_argument("task", choices=["ask", "judge", "review", "report"])
    parser.add_argument("--judge", choices=list(PROVIDERS), default=GROQ.name)
    arguments = parser.parse_args()
    sys.exit(main(arguments.task, PROVIDERS[arguments.judge]))
