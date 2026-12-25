"""RAG step 2: split documents into overlapping fixed-size word windows.

This is deliberately the simplest strategy. It ignores sentences and headings,
so its failures are easy to see (Milestone 0.4 studies them).
"""

import re
from dataclasses import dataclass

from phase0.documents import Document


@dataclass(frozen=True)
class Chunk:
    """A passage that is embedded and retrieved as one unit."""

    chunk_id: str
    doc_id: str
    title: str
    text: str


def chunk_document(document: Document, *, size: int, overlap: int) -> list[Chunk]:
    """Split one document into windows of `size` words sharing `overlap` words.

    Each chunk is a slice of the original text, so headings and line breaks
    inside it survive (joining split words would flatten them).
    """
    if size <= 0 or not 0 <= overlap < size:
        raise ValueError("Need size > 0 and 0 <= overlap < size.")

    word_spans = [match.span() for match in re.finditer(r"\S+", document.text)]
    chunks: list[Chunk] = []
    start = 0
    while True:
        window = word_spans[start : start + size]
        chunks.append(
            Chunk(
                chunk_id=f"{document.doc_id}#{len(chunks)}",
                doc_id=document.doc_id,
                title=document.title,
                text=document.text[window[0][0] : window[-1][1]],
            )
        )
        if start + size >= len(word_spans):  # this window reached the end
            return chunks
        start += size - overlap


def chunk_documents(documents: list[Document], *, size: int, overlap: int) -> list[Chunk]:
    """Chunk every document. Chunks never span two documents."""
    return [
        chunk
        for document in documents
        for chunk in chunk_document(document, size=size, overlap=overlap)
    ]
