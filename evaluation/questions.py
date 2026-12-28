"""The labelled test questions. Written before the first measurement (ADR-015).

"dev" questions guided the choices. "test" questions were used once, for the final
comparison in 3.3. A question that influenced the search can no longer judge it, so
the next decision needs new questions.
"""

import json
from dataclasses import dataclass
from pathlib import Path

QUESTIONS_FILE = Path(__file__).with_name("retrieval_questions.json")


@dataclass(frozen=True)
class Question:
    id: str
    type: str
    split: str  # "dev" or "test"
    question: str
    evidence: tuple[tuple[str, str], ...]  # (document, words); empty: no answer exists.


def load_questions() -> list[Question]:
    return [
        Question(
            item["id"],
            item["type"],
            item["split"],
            item["question"],
            tuple((evidence["document"], evidence["text"]) for evidence in item["evidence"]),
        )
        for item in json.loads(QUESTIONS_FILE.read_text(encoding="utf-8"))
    ]
