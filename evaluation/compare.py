"""Compare versions of the bot by its replies: rules and judge together (Milestone 4.2b).

    python -m evaluation.compare judge       # judge all new replies (--judge cloudflare)
    python -m evaluation.compare review --judge cloudflare    # a person grades what it flagged
    python -m evaluation.compare practice    # the four prompts on the practice questions
    python -m evaluation.compare passages    # three passages against five, with the decision

A reply is bad if the rules of 4.1 don't call it correct, or if the judge of 4.2
finds something wrong. Refusals are graded by the rules only.

Only the judge that passed the test of 4.2 (Groq) decides alone. With another one the
person has the last word. Fixed on 2026-12-29, before that judge saw these replies:
the person grades every reply it flagged, unless the rules reject it anyway or the person
graded it in 4.2, mixed with as many unflagged ones (at least 10), half of them with three
passages and half with five. It doesn't say which is which. The person's grade counts,
also for the unflagged replies. The rule in `decide` stays the same.
"""

import argparse
import asyncio
import hashlib
import json
import statistics
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.rag.documents import load_documents
from evaluation.answers import OtherExperiment, file_name
from evaluation.grading import IMPROVEMENT_QUESTIONS_FILE, load_answer_questions
from evaluation.human import GRADES_FILE, NotFinished, ask_person, load_grades
from evaluation.judge import (
    GROQ, PROVIDERS, JudgeClient, JudgeError, Provider, judge_cases, make_setup, ready, result_file,
)
from evaluation.judging import (
    CRITERIA, RESULTS, Case, Grades, is_bad, load_cases, passage_texts, rules_find,
)
from evaluation.prompts import VERSIONS
from scripts.ingest import DOCUMENTS

Key = tuple[str, str, tuple[str, ...]]  # Question, reply, passages.
Row = Mapping[str, Any]

REVIEW_FILE = RESULTS / "human-grades-passages.json"
FEWEST_UNFLAGGED = 10


class Missing(Exception):
    """An answer has no verdict yet, so nothing can be said about it."""


@dataclass(frozen=True)
class Summary:
    questions: int
    correct: int  # By the rules alone, as in 4.1.
    bad: list[str]  # By rules or judge.
    false_answers: int
    false_refusals: int
    second_attempts: int
    tokens: float  # Per reply that needed the model.


def _key(row: Row) -> Key:
    return row["id"], row["reply"], tuple(row["passages"])


def _rows(path: Path) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))["results"]


def _case_id(key: Key) -> str:
    return f"{key[0]}/{hashlib.sha256(repr(key).encode()).hexdigest()[:8]}"


def new_cases(paths: Sequence[Path], known: Mapping[Key, Grades]) -> list[Case]:
    """Every different answer in these files that has no verdict yet."""
    questions = {
        q.id: q for q in load_answer_questions() + load_answer_questions(IMPROVEMENT_QUESTIONS_FILE)
    }
    keys = dict.fromkeys(
        _key(row) for path in paths for row in _rows(path) if row["outcome"] == "answer"
    )
    return [
        Case(_case_id(key), questions[key[0]], key[1], key[2], "real", "rest")
        for key in keys if key not in known
    ]


def known_verdicts(judge: Provider = GROQ) -> dict[Key, Row]:
    """What this judge said about the replies of 4.1, when it was tested."""
    keys = {case.id: (case.question.id, case.reply, case.passages) for case in load_cases()}
    found: dict[Key, Row] = {}
    for half in ("tune", "test", "rest"):
        if (path := result_file(judge, half, 1)).exists():
            found |= {keys[row["id"]]: row for row in _rows(path)}
    return found


def all_verdicts(paths: Sequence[Path], judge: Provider = GROQ) -> dict[Key, Row]:
    found = known_verdicts(judge)
    if (file := result_file(judge, "prompts", 1)).exists():
        saved = {row["id"]: row for row in _rows(file)}
        for path in paths:
            for row in _rows(path):
                if row["outcome"] == "answer" and _case_id(_key(row)) in saved:
                    found.setdefault(_key(row), saved[_case_id(_key(row))])
    return found


def is_bad_reply(row: Row, verdicts: Mapping[Key, Grades]) -> bool:
    if row["grade"] != "correct":
        return True
    if row["outcome"] != "answer":
        return False
    if _key(row) not in verdicts:
        raise Missing(f"{row['id']} has no final verdict. Run judge, then review.")
    return is_bad(verdicts[_key(row)])


def person_verdicts() -> dict[Key, Grades]:
    """The person's grades of 4.2 for replies the bot really gave."""
    cases = [case for case in load_cases() if case.half != "rest"]
    grades = load_grades(GRADES_FILE, cases)
    return {_case_key(case): grades[case.id] for case in cases if case.kind == "real"}


def _case_key(case: Case) -> Key:
    return case.question.id, case.reply, case.passages


def to_review(
    three: Sequence[Path],
    five: Sequence[Path],
    judged: Mapping[Key, Grades],
    graded: Mapping[Key, Grades],
) -> list[Case]:
    """What the person grades: all flagged replies and as many others, in a mixed order."""
    sides = [
        sorted((c for c in new_cases(paths, graded) if not rules_find(c)), key=_shuffled)
        for paths in (three, five)
    ]
    for case in (case for side in sides for case in side):
        if _case_key(case) not in judged:
            raise Missing(f"{case.question.id} has no verdict. Run judge first.")
    chosen = [case for side in sides for case in side if is_bad(judged[_case_key(case)])]
    each = (max(len(chosen), FEWEST_UNFLAGGED) + 1) // 2
    seen = {(case.question.id, case.reply) for case in chosen}
    for side in sides:
        others = []
        for case in side:
            # The same words again would only cost the person time.
            if len(others) < each and (case.question.id, case.reply) not in seen:
                seen.add((case.question.id, case.reply))
                others.append(case)
        chosen += others
    return sorted(chosen, key=_shuffled)


def _shuffled(case: Case) -> str:
    """An order that has nothing to do with the verdict, but is the same every time."""
    return hashlib.sha256(f"review {case.id}".encode()).hexdigest()


def final_verdicts(
    judged: Mapping[Key, Row], graded: Mapping[Key, Grades], provider: Provider
) -> dict[Key, Row]:
    """A flag of a judge that didn't pass is left out until the person has graded the reply."""
    if provider.decides:
        return dict(judged)
    return {key: row for key, row in judged.items() if not is_bad(row)} | dict(graded)


def summary(rows: Sequence[Row], verdicts: Mapping[Key, Grades]) -> Summary:
    used = [row for row in rows if row["attempts"]]
    return Summary(
        questions=len(rows),
        correct=sum(row["grade"] == "correct" for row in rows),
        # Requests for a person don't reach the search, and their rules changed in between.
        bad=[r["id"] for r in rows if r["behaviour"] != ["human"] and is_bad_reply(r, verdicts)],
        false_answers=sum(row["grade"] == "false_answer" for row in rows),
        false_refusals=sum(row["grade"] == "false_refusal" for row in rows),
        second_attempts=sum(row["attempts"] > 1 for row in used),
        tokens=statistics.mean(row["input_tokens"] + row["output_tokens"] for row in used),
    )


def decide(three: Sequence[Summary], five: Sequence[Summary]) -> tuple[bool, list[str]]:
    """The rule that was fixed before measuring five passages, and what speaks against."""
    against = []
    bad_before, bad_now = (sum(len(run.bad) for run in runs) for runs in (three, five))
    if bad_now >= bad_before:
        against.append(f"not fewer bad replies: {bad_before} with three passages, {bad_now} with five")
    if any(run.false_answers for run in five):
        against.append("false answers")
    before, now = (sum(run.false_refusals for run in runs) for runs in (three, five))
    if now > before:
        against.append(f"more false refusals: {before} with three passages, {now} with five")
    if any(run.questions == 40 and run.correct < 38 for run in five):
        against.append("fewer than 38 of the 40 development questions correct")
    more = round(_tokens(five) / _tokens(three) - 1, 3)
    if more > 0.6:
        against.append(f"{more:.0%} more tokens")
    return not against, against


def _tokens(runs: Sequence[Summary]) -> float:
    return sum(r.tokens * r.questions for r in runs) / sum(r.questions for r in runs)


def _show(name: str, paths: Sequence[Path], verdicts: Mapping[Key, Row]) -> list[Summary]:
    summaries = []
    for number, path in enumerate(paths, start=1):
        result = summary(_rows(path), verdicts)
        summaries.append(result)
        print(f"{name:<4} run {number}: {len(result.bad)} of {result.questions} bad   "
              f"rules: {result.correct} correct   false answers {result.false_answers}   "
              f"false refusals {result.false_refusals}   second attempts {result.second_attempts}   "
              f"{result.tokens:.0f} tokens")
        for row in _rows(path):
            if row["id"] in result.bad:
                print(f"    {row['id']}: {row['grade']} by the rules\n      Q {row['question']}\n      A {row['reply']}")
                verdict = verdicts.get(_key(row), {})
                for criterion in CRITERIA:
                    if verdict and not verdict[criterion]:
                        reason = verdict.get(f"{criterion}_problem")
                        print(f"      judge, not {criterion}: {reason}" if reason is not None
                              else f"      person, not {criterion}")
    return summaries


def all_answers(passages: int) -> list[Path]:
    """What the decision between three and five passages needs."""
    return [RESULTS / _file(split, run, passages)
            for split in ("practice", "check", "dev") for run in (1, 2)]


async def judge(provider: Provider) -> int:
    try:
        provider, key = ready(provider)
    except JudgeError as error:
        print(error, file=sys.stderr)
        return 1
    cases = new_cases(all_answers(3) + all_answers(5), known_verdicts(provider))
    client = JudgeClient(key, provider)
    try:
        texts = passage_texts(load_documents(DOCUMENTS))
        file = result_file(provider, "prompts", 1)
        rows = await judge_cases(client, cases, texts, file, make_setup(provider))
    except (OtherExperiment, JudgeError) as error:
        print(error, file=sys.stderr)
        return 1
    finally:
        await client.close()
    done = {row["id"] for row in rows}
    left = sum(case.id not in done for case in cases)
    print(f"{len(cases) - left} of {len(cases)} different answers are judged")
    return 1 if left else 0


def _review_cases(provider: Provider) -> list[Case]:
    three, five = all_answers(3), all_answers(5)
    return to_review(three, five, all_verdicts(three + five, provider), person_verdicts())


def review(provider: Provider) -> int:
    if provider.decides:
        print("This judge passed its test, so its flags need no review.")
        return 0
    try:
        ask_person(_review_cases(provider), REVIEW_FILE, passage_texts(load_documents(DOCUMENTS)))
    except Missing as error:
        print(error, file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. Finished replies are saved.")
    return 0


def _final(paths: Sequence[Path], provider: Provider) -> dict[Key, Row]:
    judged = all_verdicts(paths, provider)
    if provider.decides:
        return judged
    cases = _review_cases(provider)
    try:
        grades = load_grades(REVIEW_FILE, cases)
    except NotFinished:
        raise Missing("The person hasn't graded everything yet. Run review.") from None
    own = {_case_key(case): grades[case.id] for case in cases}
    return final_verdicts(judged, person_verdicts() | own, provider)


def _file(split: str, run: int, passages: int) -> str:
    # The old prompt is the bot's own. The first runs with it were made by name.
    named = split != "dev" and passages == 3
    return file_name(split, run, "old" if named else None, passages)


def main(task: str, provider: Provider) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    if task == "judge":
        return asyncio.run(judge(provider))
    if task == "review":
        return review(provider)
    try:
        if task == "practice":
            for name in VERSIONS:
                path = RESULTS / file_name("practice", 1, name)
                _show(name, [path], all_verdicts([path], provider))
            return 0
        results: dict[int, list[Summary]] = {3: [], 5: []}
        for split in ("practice", "check", "dev"):
            for passages, runs in results.items():
                print(f"\n{split} questions, {passages} passages")
                paths = [RESULTS / _file(split, run, passages) for run in (1, 2)]
                runs += _show(str(passages), paths, _final(paths, provider))
        kept, against = decide(results[3], results[5])
    except Missing as error:
        print(error, file=sys.stderr)
        return 1
    print(f"\nRule fixed in advance: {'met, five passages' if kept else 'NOT met, three passages'}")
    for reason in against:
        print(f"  {reason}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Compare versions of the bot by its replies.")
    parser.add_argument("task", choices=["judge", "review", "practice", "passages"])
    parser.add_argument("--judge", choices=list(PROVIDERS), default="groq")
    arguments = parser.parse_args()
    sys.exit(main(arguments.task, PROVIDERS[arguments.judge]))
