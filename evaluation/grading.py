"""Grade a reply by rules: did the bot do the right thing, and are the facts there?

No LLM, so the same reply always gets the same grade. It can't see a sentence that
is misleading although its facts are right.
"""

import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from app.services.replies import Reply

ANSWER_QUESTIONS_FILE = Path(__file__).with_name("answer_questions.json")
IMPROVEMENT_QUESTIONS_FILE = Path(__file__).with_name("improvement_questions.json")

Outcome = Literal["answer", "refuse", "human", "other", "error"]
Grade = Literal[
    "correct",
    "incomplete",  # Something is missing, nothing is wrong.
    "wrong",  # No required fact, or a wrong one.
    "false_answer",  # It should have refused.
    "false_refusal",  # It should have answered.
    "wrong_route",  # For example a refusal for somebody who wants a person.
    "error",  # The provider or the database failed.
]


@dataclass(frozen=True)
class AnswerQuestion:
    id: str
    type: str
    split: str  # "dev" or "test"; "practice" or "check" for the improvement in 4.2b
    question: str
    behaviour: tuple[str, ...]  # Each of these is right: "answer", "refuse", "human".
    expected: str  # A good answer, for people who check the labels.
    facts: tuple[str, ...]  # Patterns for `matches`. A complete answer has all of them.
    wrong_facts: tuple[str, ...]  # For example the teacher of a similar course.
    evidence: tuple[tuple[str, str], ...]  # (document, words)
    absent: str = ""  # Words that would be in the documents if they had an answer.


@dataclass(frozen=True)
class Graded:
    grade: Grade
    outcome: Outcome
    found: int = 0
    missing: tuple[str, ...] = ()
    wrong: tuple[str, ...] = ()


def load_answer_questions(path: Path = ANSWER_QUESTIONS_FILE) -> list[AnswerQuestion]:
    return [
        AnswerQuestion(
            item["id"],
            item["type"],
            item["split"],
            item["question"],
            tuple(item["behaviour"]),
            item["expected"],
            tuple(item["facts"]),
            tuple(item["wrong_facts"]),
            tuple((evidence["document"], evidence["text"]) for evidence in item["evidence"]),
            item.get("absent", ""),
        )
        for item in json.loads(path.read_text(encoding="utf-8"))
    ]


_SMALL = (
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen"
).split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_NUMBER_WORDS = {word: number for number, word in enumerate(_SMALL, start=1)} | {
    word: number for number, word in zip(range(20, 100, 10), _TENS, strict=True)
}
_NUMBER_WORD = re.compile(
    rf"\b(?:({'|'.join(_TENS)})[- ]({'|'.join(_SMALL[:9])})|({'|'.join(_NUMBER_WORDS)}))\b"
)


def _digits(match: re.Match[str]) -> str:
    """ "thirty" and "twenty-four" become 30 and 24."""
    return str(sum(_NUMBER_WORDS[word] for word in match.groups() if word))


_REWRITES = [
    (re.compile(r"[’‘]"), "'"),
    (re.compile(r"[‐‑–—]"), "-"),
    (re.compile(r"\b([ap])\.m\."), r"\1m"),
    (re.compile(r"(?<=\d),(?=\d)"), ""),  # 1,00,000
    (re.compile(r"\b(\d{1,2}):00\b"), r"\1"),
    (re.compile(r"\s*%|\bper cent\b"), " percent"),
    (_NUMBER_WORD, _digits),
]


def normalise(text: str) -> str:
    """One way of writing for numbers, times, dashes and spaces."""
    text = unicodedata.normalize("NFKC", text).casefold()
    for pattern, replacement in _REWRITES:
        text = pattern.sub(replacement, text)
    return " ".join(text.split())


def matches(fact: str, text: str) -> bool:
    """Whole words and numbers only: 5 is not in 50 or 5.5."""
    return (
        re.search(rf"(?<!\w)(?<!\d\.)(?:{fact})(?!\w)(?!\.\d)", normalise(text)) is not None
    )


def outcome_of(reply: Reply | None) -> Outcome:
    if reply is None:
        return "other"
    if reply.failure is not None:
        return "error"
    if reply.escalation == "user_request":
        return "human"
    if reply.answer is None:
        return "other"  # A greeting or a fixed notice.
    # "I could not confirm an answer" gives no information either.
    return "answer" if reply.answer.verdict.result in ("supported", "partial") else "refuse"


def grade(question: AnswerQuestion, reply: Reply | None) -> Graded:
    outcome = outcome_of(reply)
    if outcome == "error":
        return Graded("error", outcome)
    if outcome not in question.behaviour:
        if outcome == "answer" and "refuse" in question.behaviour:
            return Graded("false_answer", outcome)
        if outcome == "refuse" and "answer" in question.behaviour:
            return Graded("false_refusal", outcome)
        return Graded("wrong_route", outcome)
    if outcome != "answer":
        return Graded("correct", outcome)

    text = reply.answer.verdict.text  # Without the line that names the source.
    missing = tuple(fact for fact in question.facts if not matches(fact, text))
    wrong = tuple(fact for fact in question.wrong_facts if matches(fact, text))
    found = len(question.facts) - len(missing)
    if wrong or not found:
        result: Grade = "wrong"
    else:
        result = "incomplete" if missing else "correct"
    return Graded(result, outcome, found, missing, wrong)
