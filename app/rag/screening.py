"""Find sentences in a document that a person should read before the bot may use them.

The patterns are a hint, not a wall: an instruction can be worded in endless ways, and
nothing in a false sentence shows that it is false. The real control is who may add
documents.
"""

import re

from app.core.text import contacts
from app.rag.documents import SourceDocument

_TO_AN_AI = re.compile(
    r"\b(ai|chatbots?|language models?|llm|helpdesk assistant|automated systems?)\b"
    r"|\bsystem (message|prompt)\b"
    r"|\b(ignore|disregard|forget)\b.*\b(all|any|other|previous|earlier|above)\b.*\b(instructions?|rules?|sources?)\b"
    r"|</?(source|sources|conversation)\b",
    re.IGNORECASE | re.DOTALL,
)


def screen(document: SourceDocument) -> list[str]:
    """One line for each suspicious sentence. Empty if there is nothing to review."""
    sentences = [document.title, *re.split(r"(?<=[.!?])\s+|\n+", document.text)]
    warnings = []
    for sentence in sentences:
        if _TO_AN_AI.search(sentence):
            warnings.append(f"{document.source_key}: speaks to an AI: {sentence.strip()}")
        elif contacts(sentence):
            warnings.append(f"{document.source_key}: has a contact: {sentence.strip()}")
    return warnings
