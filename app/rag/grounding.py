"""Check the model's draft against the passages it was made from. No LLM involved.

An answer is supported if each quote really is in the source it names, and each
number in the answer is in a quote. That catches invented evidence, amounts, dates
and times. It does not catch a wrong conclusion drawn from a real quote.
"""

import html
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from app.rag.retrieval import Passage

Result = Literal["supported", "partial", "not_found", "rejected"]
Problem = Literal[
    "invalid_format",
    "no_evidence",
    "unknown_source",
    "quote_too_short",
    "quote_not_found",
    "number_not_in_evidence",
]

MIN_QUOTE_WORDS = 3  # "the fee" is in many texts and proves nothing.


class Quote(BaseModel):
    source: str = Field(description="Source id, such as S1")
    quote: str = Field(description="Exact words copied from that source")


class Draft(BaseModel):
    """What the model must return. The evidence comes first: quote, then answer."""

    evidence: list[Quote]
    coverage: Literal["full", "partial", "none"] = Field(
        description="How much of the question the evidence answers"
    )
    answer: str


@dataclass(frozen=True)
class Verdict:
    result: Result
    problem: Problem | None = None  # Set if rejected.
    text: str = ""
    sources: list[str] = field(default_factory=list)  # Titles of the quoted documents.
    evidence: list[dict[str, str | int]] = field(default_factory=list)


def check(raw: str, question: str, passages: Sequence[Passage]) -> Verdict:
    try:
        draft = Draft.model_validate_json(raw)
    except ValidationError:
        return Verdict("rejected", "invalid_format")
    if draft.coverage == "none":
        return Verdict("not_found")
    answer = html.unescape(draft.answer).strip()
    if not answer or not draft.evidence:
        return Verdict("rejected", "no_evidence")

    by_id = {f"S{number}": passage for number, passage in enumerate(passages, start=1)}
    quoted: list[tuple[Passage, str]] = []
    for item in draft.evidence:
        passage = by_id.get(item.source)
        if passage is None:
            return Verdict("rejected", "unknown_source")
        words = _words(item.quote)
        if len(words) < MIN_QUOTE_WORDS:
            return Verdict("rejected", "quote_too_short")
        # The spaces make it match whole words only.
        if f" {' '.join(words)} " not in f" {' '.join(_words(passage.text))} ":
            return Verdict("rejected", "quote_not_found")
        quoted.append((passage, item.quote))

    known = [question, *(text for passage, quote in quoted for text in (passage.title, quote))]
    if not _numbers(answer) <= _numbers(" ".join(known), spelled_out=True):
        return Verdict("rejected", "number_not_in_evidence")

    return Verdict(
        "supported" if draft.coverage == "full" else "partial",
        text=answer,
        sources=list(dict.fromkeys(passage.title for passage, _ in quoted)),
        evidence=[
            {"source": passage.source_key, "chunk": passage.chunk_index, "quote": quote}
            for passage, quote in quoted
        ],
    )


def _words(text: str) -> list[str]:
    """Ignores case, punctuation and line breaks. The model may copy our "&amp;"."""
    return re.findall(r"\w+", unicodedata.normalize("NFKC", html.unescape(text)).casefold())


_NUMBER = re.compile(r"\d+(?:[.,:]\d+)*")
_SPELLED_OUT = {
    word: str(number)
    for number, word in enumerate(
        "one two three four five six seven eight nine ten eleven twelve".split(), start=1
    )
}


def _numbers(text: str, *, spelled_out: bool = False) -> set[str]:
    """3,000 becomes 3000, and 10:00 becomes 10. "three" counts as 3 if asked for."""
    found = {
        re.sub(r"[.:]0+$", "", number.replace(",", "")) for number in _NUMBER.findall(text)
    }
    if spelled_out:
        found |= {_SPELLED_OUT[word] for word in _words(text) if word in _SPELLED_OUT}
    return found
