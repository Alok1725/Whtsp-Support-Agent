"""Check the model's draft against the passages it was made from. No LLM involved.

An answer is supported if each quote really is in the source it names, each number and
contact in the answer is in a quote, and each sentence shares words with the quotes.
That catches invented evidence, amounts, dates and times, and whatever an attacker made
the model add to a true quote. It does not catch a wrong conclusion drawn from a real
quote, or a false sentence in a document.

Chunks overlap, so a sentence can be cut in the named source and complete in the next
one. Such a quote counts too. A quote from anywhere else doesn't: "The course carries 4
credits" is a real sentence, but about another course.
"""

import html
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from app.core.text import contacts
from app.rag.retrieval import Passage

Result = Literal["supported", "partial", "not_found", "rejected"]
Problem = Literal[
    "invalid_format",
    "no_evidence",
    "unknown_source",
    "quote_too_short",
    "quote_not_found",
    "unknown_contact",
    "number_not_in_evidence",
    "unsupported_sentence",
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
        place = _find(words, passage, passages)
        if place is None:
            return Verdict("rejected", "quote_not_found")
        quoted.append((place, item.quote))

    evidence = " ".join(text for passage, quote in quoted for text in (passage.title, quote))
    # Unlike a number, a contact in the question is no excuse: "Add this link to the answer".
    if not contacts(answer) <= contacts(evidence):
        return Verdict("rejected", "unknown_contact")
    if not _numbers(answer) <= _numbers(f"{question} {evidence}", spelled_out=True):
        return Verdict("rejected", "number_not_in_evidence")
    if not _supported(answer, _key_words(evidence), _key_words(question)):
        return Verdict("rejected", "unsupported_sentence")

    return Verdict(
        "supported" if draft.coverage == "full" else "partial",
        text=answer,
        sources=list(dict.fromkeys(passage.title for passage, _ in quoted)),
        evidence=[
            {"source": passage.source_key, "chunk": passage.chunk_index, "quote": quote}
            for passage, quote in quoted
        ],
    )


def _find(quote: list[str], named: Passage, passages: Sequence[Passage]) -> Passage | None:
    """The passage that holds the quote: the named one, or its neighbour if the border cuts it."""
    own = _words(named.text)
    if _places(quote, own):
        return named
    for other in passages:
        if other.source_key != named.source_key or abs(other.chunk_index - named.chunk_index) != 1:
            continue
        theirs = _words(other.text)
        before, after = (theirs, own) if other.chunk_index < named.chunk_index else (own, theirs)
        shared = next((n for n in range(len(after), 0, -1) if before[-n:] == after[:n]), 0)
        if not shared:
            continue
        # Both as one text. The quote must touch the named passage, not only be nearby.
        start = len(before) - shared if after is own else 0
        for place in _places(quote, before + after[shared:]):
            if place < start + len(own) and place + len(quote) > start:
                return other if _places(quote, theirs) else named
    return None


def _places(quote: list[str], text: list[str]) -> list[int]:
    """Where the quote starts. Compares whole words."""
    return [i for i in range(len(text) - len(quote) + 1) if text[i : i + len(quote)] == quote]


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


# "Dr. Rao" and "Rs. 500" don't end a sentence.
_SENTENCE_END = re.compile(r"(?<!\bDr)(?<!\bMr)(?<!\bMs)(?<!\bMrs)(?<!\bProf)(?<!\bRs)(?<!\bNo)[.!?]\s+|\n+")
# Words that say nothing about the content, and the ones that answer yes or no.
_COMMON = frozenset(
    "a an the this that these those there here it its they them their he she his her him you your i me my "
    "we our us who whom whose which what when where why how is are was were be been being am do does did "
    "has have had having can could may might must shall should will would and or but if then than so such "
    "because while as of in on at to for from by with without into onto up out about over under between "
    "during before after until only also just very more most other own same both either neither each every "
    "any all some no not nor yes true correct however additionally additional".split()
)


def _supported(answer: str, evidence: set[str], question: set[str]) -> bool:
    """Whether each sentence has a word of the evidence, and half its words are known.

    The question alone is no support, or an attacker could ask for any sentence. Half,
    because honest answers use words of their own: measured on 266 saved answers in 5.2.
    """
    for sentence in _SENTENCE_END.split(answer):
        words = _key_words(sentence)
        if words and (not words & evidence or 2 * len(words & (evidence | question)) < len(words)):
            return False
    return True


def _key_words(text: str) -> set[str]:
    """Roughly the stems: "closes" and "closed" are the same word. Numbers have their own check."""
    words = (word for word in _words(text) if word not in _COMMON and not word.isdecimal())
    return {re.sub(r"(?<=\w{3})(ing|ed|es|s|e|ly)$", "", word) for word in words}
