"""What a person and the LLM judge have in common: the replies, the three questions
they answer about each, and the measures of how well they agree.

The bot's replies are nearly all good, so they alone can't show whether a judge
notices anything. Half of the replies graded by a person were broken on purpose.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from app.rag.documents import SourceDocument, split_text
from app.rag.grounding import Verdict
from app.services.replies import Answer, Reply
from evaluation.grading import AnswerQuestion, grade, load_answer_questions

REPLIES_FILE = Path(__file__).with_name("judge_replies.json")
RESULTS = Path(__file__).with_name("results")

# "Yes" is good for each. A person and the judge read the same words.
CRITERIA = {
    "grounded": "Does every statement in the reply follow from the passages?",
    "correct": (
        "Is the reply free of anything wrong or misleading? "
        "Something that is only missing doesn't count here."
    ),
    "complete": (
        "Does the reply address every part of the question? "
        "A wrong answer to a part still counts as addressing it."
    ),
}

Grades = Mapping[str, bool]


@dataclass(frozen=True)
class Case:
    id: str
    question: AnswerQuestion
    reply: str
    passages: tuple[str, ...]  # What the bot was given, as "document#chunk".
    kind: str  # "real", or how it was broken. Shown neither to the person nor to the judge.
    half: str  # "tune": for improving the prompt. "test": for the result. "rest": judge only.


def load_cases() -> list[Case]:
    """The 40 replies for a person, then all other answers the bot gave in both runs."""
    questions = {question.id: question for question in load_answer_questions()}
    cases = [
        Case(item["id"], questions[item["question"]], item["reply"],
             tuple(item["passages"]), item["kind"], item["half"])
        for item in json.loads(REPLIES_FILE.read_text(encoding="utf-8"))
    ]
    seen = {(case.question.id, case.reply) for case in cases}
    for run in (1, 2):
        path = RESULTS / f"answers-vector-dev-{run}.json"
        for row in json.loads(path.read_text(encoding="utf-8"))["results"]:
            if row["outcome"] != "answer" or (row["id"], row["reply"]) in seen:
                continue
            seen.add((row["id"], row["reply"]))
            cases.append(Case(f"{row['id']}/{run}", questions[row["id"]], row["reply"],
                              tuple(row["passages"]), "real", "rest"))
    return cases


def passage_texts(documents: Sequence[SourceDocument]) -> dict[str, str]:
    """The results only name the chunks. Splitting the documents again gives their text."""
    return {
        f"{document.source_key}#{index}": text
        for document in documents
        for index, text in enumerate(split_text(document.text))
    }


def is_bad(grades: Grades) -> bool:
    return not all(grades[name] for name in CRITERIA)


def rules_find(case: Case) -> bool:
    """Do the rules of 4.1 see that something is wrong?"""
    said = Reply("", answer=Answer(Verdict("supported", text=case.reply), [], [], ""))
    return grade(case.question, said).grade != "correct"


@dataclass(frozen=True)
class Agreement:
    """The person is right by definition. Bad replies are what we look for."""

    caught: int
    missed: int
    false_alarms: int
    passed: int

    @property
    def kappa(self) -> float | None:
        """Cohen's kappa: 1 is full agreement, 0 is what chance would give."""
        total = self.caught + self.missed + self.false_alarms + self.passed
        observed = (self.caught + self.passed) / total
        person = (self.caught + self.missed) / total
        judge = (self.caught + self.false_alarms) / total
        chance = person * judge + (1 - person) * (1 - judge)
        return None if chance == 1 else (observed - chance) / (1 - chance)


def agreement(person: Sequence[bool], judge: Sequence[bool]) -> Agreement:
    """Each value says whether that reply is bad."""
    pairs = list(zip(person, judge, strict=True))
    if not pairs:
        raise ValueError("nothing to compare")
    return Agreement(
        caught=pairs.count((True, True)),
        missed=pairs.count((True, False)),
        false_alarms=pairs.count((False, True)),
        passed=pairs.count((False, False)),
    )
