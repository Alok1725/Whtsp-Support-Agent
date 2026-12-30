"""A person grades the 40 replies that the judge is measured against.

    python -m evaluation.human

Some replies were broken on purpose; it doesn't say which. Every reply is saved
when its three answers are given, so you can stop and continue at any time.
"""

import json
import sys
import textwrap
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from app.rag.documents import load_documents
from evaluation.judging import CRITERIA, RESULTS, Case, Grades, load_cases, passage_texts
from scripts.ingest import DOCUMENTS

GRADES_FILE = RESULTS / "human-grades.json"
HINT = (
    "Details that nobody asked for may be missing. Example: \"When does the gym open?\" - \"At "
    "6 AM.\" is correct and complete, even if the passage also says that you need sports shoes."
)
KEYS = "y = yes, n = no, m = more passages, b = back to the last reply, q = stop"


class NotFinished(Exception):
    """The judge must not run before the person is done, or it could influence them."""


def ask_person(
    cases: Sequence[Case],
    path: Path,
    texts: Mapping[str, str],
    *,
    read: Callable[[str], str] = input,
    show: Callable[[str], None] = print,
) -> None:
    done = _saved(path, cases)
    number = next((i for i, case in enumerate(cases) if case.id not in done), len(cases))
    while number < len(cases):
        case = cases[number]
        show(_page(case, texts, number + 1, len(cases)))
        grades = _grade(case, texts, read, show)
        if grades == "q":
            show(f"Stopped. {len(done)} of {len(cases)} are saved.")
            return
        if grades == "b":
            number = max(0, number - 1)
            continue
        done[case.id] = grades
        _save(path, cases, done)
        number += 1
    show(f"All {len(cases)} replies are graded. Thank you!")


def _grade(
    case: Case, texts: Mapping[str, str], read: Callable[[str], str], show: Callable[[str], None]
) -> dict[str, bool] | str:
    """The three grades, or "b" or "q"."""
    grades: dict[str, bool] = {}
    for name, question in CRITERIA.items():
        while name not in grades:
            key = read(f"{name.upper()}: {question} [y/n] ").strip().lower()
            if key in ("b", "q"):
                return key
            if key == "m":
                show(_passages(case.passages, texts))
            elif key in ("y", "yes", "n", "no"):
                grades[name] = key.startswith("y")
            else:
                show(KEYS)
    return grades


def _page(case: Case, texts: Mapping[str, str], number: int, total: int) -> str:
    # The passages with the evidence are enough for most replies; "m" shows the others.
    needed = [
        name for name in case.passages
        if any(" ".join(words.split()) in " ".join(texts[name].split())
               for document, words in case.question.evidence if name.startswith(f"{document}#"))
    ]
    more = "" if len(needed or case.passages) == len(case.passages) else "\n(m: more passages)"
    return "\n".join([
        "", "=" * 78, f"Reply {number} of {total}      {KEYS}", _wrap(HINT), "=" * 78,
        _passages(needed or case.passages, texts) + more,
        "", _wrap("A GOOD ANSWER: " + case.question.expected),
        "", _wrap("QUESTION: " + case.question.question),
        _wrap("REPLY:    " + case.reply), "",
    ])


def _passages(names: Sequence[str], texts: Mapping[str, str]) -> str:
    return "\n\n".join(f"[{name}]\n{_wrap(' '.join(texts[name].split()))}" for name in names)


def _wrap(text: str) -> str:
    return textwrap.fill(text, 78, initial_indent="  ", subsequent_indent="  ")


def _save(path: Path, cases: Sequence[Case], done: Mapping[str, Grades]) -> None:
    rows = [
        {"id": case.id, "question": case.question.id, "reply": case.reply, **done[case.id]}
        for case in cases if case.id in done
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(rows, indent=1, ensure_ascii=False) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def _saved(path: Path, cases: Sequence[Case]) -> dict[str, Grades]:
    if not path.exists():
        return {}
    replies = {case.id: case.reply for case in cases}
    return {
        row["id"]: {name: row[name] for name in CRITERIA}
        for row in json.loads(path.read_text(encoding="utf-8"))
        if replies.get(row["id"]) == row["reply"]  # A grade belongs to one exact text.
    }


def load_grades(path: Path, cases: Sequence[Case]) -> dict[str, Grades]:
    grades = _saved(path, cases)
    if len(grades) < len(cases):
        raise NotFinished(
            f"{len(grades)} of {len(cases)} replies are graded. Run python -m evaluation.human."
        )
    return grades


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    cases = [case for case in load_cases() if case.half != "rest"]
    try:
        ask_person(cases, GRADES_FILE, passage_texts(load_documents(DOCUMENTS)))
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. Finished replies are saved.")


if __name__ == "__main__":
    main()
