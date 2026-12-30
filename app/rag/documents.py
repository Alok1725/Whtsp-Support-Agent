"""Load the source documents and split them into overlapping word windows.

The same method and sizes as Phase 0, where they were measured (8/8 hit@3). A
unit test checks that both give identical chunks.
"""

import re
from dataclasses import dataclass
from pathlib import Path

from app.core.text import has_hidden_text, remove_invisible

CHUNK_SIZE = 80  # words
CHUNK_OVERLAP = 20  # words


@dataclass(frozen=True)
class SourceDocument:
    source_key: str  # The file name without its extension.
    title: str
    text: str


def load_documents(folder: Path) -> list[SourceDocument]:
    """Read every .md file, sorted by name. An empty folder is an error."""
    paths = sorted(folder.glob("*.md"))
    if not paths:
        raise FileNotFoundError(f"No .md documents found in {folder}")
    return [_parse(path) for path in paths]


def _parse(path: Path) -> SourceDocument:
    """A leading '# Heading' is the title; otherwise the file name is."""
    text = path.read_text(encoding="utf-8")
    if has_hidden_text(text):  # The model would read what the person who checks it can't see.
        raise ValueError(f"Document {path.name} contains hidden text. Remove it first.")
    text = remove_invisible(text).strip()
    title = path.stem.replace("_", " ")
    if text.startswith("# "):
        heading, _, text = text.partition("\n")
        title = heading.removeprefix("# ").strip()
    text = text.strip()
    if not text:
        raise ValueError(f"Document {path.name} has no body text.")
    return SourceDocument(path.stem, title, text)


def split_text(text: str, *, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """Windows of `size` words, each repeating the last `overlap` of the one before.

    Every chunk is a slice of the original text, so line breaks survive.
    """
    words = [match.span() for match in re.finditer(r"\S+", text)]
    chunks: list[str] = []
    start = 0
    while True:
        window = words[start : start + size]
        chunks.append(text[window[0][0] : window[-1][1]])
        if start + size >= len(words):
            return chunks
        start += size - overlap
