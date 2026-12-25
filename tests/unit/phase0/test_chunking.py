"""Unit tests for phase0.chunking."""

import math

import pytest

from phase0.chunking import chunk_document
from phase0.documents import Document


def make_document(word_count: int) -> Document:
    text = " ".join(f"w{i}" for i in range(word_count))
    return Document(doc_id="doc", title="Title", text=text)


@pytest.mark.unit
def test_matches_worked_example_from_notes() -> None:
    chunks = chunk_document(make_document(13), size=8, overlap=3)

    assert [c.text for c in chunks] == [
        "w0 w1 w2 w3 w4 w5 w6 w7",
        "w5 w6 w7 w8 w9 w10 w11 w12",
    ]


@pytest.mark.unit
def test_chunks_carry_id_and_title() -> None:
    chunks = chunk_document(make_document(13), size=8, overlap=3)

    assert [c.chunk_id for c in chunks] == ["doc#0", "doc#1"]
    assert {(c.doc_id, c.title) for c in chunks} == {("doc", "Title")}


@pytest.mark.unit
@pytest.mark.parametrize("word_count", [1, 7, 8])
def test_short_document_gives_one_chunk(word_count: int) -> None:
    document = make_document(word_count)

    chunks = chunk_document(document, size=8, overlap=3)

    assert [c.text for c in chunks] == [document.text]


@pytest.mark.unit
@pytest.mark.parametrize("words,size,overlap", [(13, 8, 3), (100, 10, 0), (101, 40, 10), (9, 8, 7)])
def test_count_formula_and_no_word_is_lost(words: int, size: int, overlap: int) -> None:
    chunks = chunk_document(make_document(words), size=size, overlap=overlap)

    assert len(chunks) == math.ceil((words - overlap) / (size - overlap))
    covered = {word for chunk in chunks for word in chunk.text.split()}
    assert covered == {f"w{i}" for i in range(words)}


@pytest.mark.unit
def test_original_formatting_inside_a_chunk_is_kept() -> None:
    # Headings and line breaks are meaningful to the LLM; don't flatten them.
    text = "## Gate timings\n\nGates close at 10 PM."

    chunks = chunk_document(Document("d", "T", text), size=50, overlap=5)

    assert chunks[0].text == text


@pytest.mark.unit
@pytest.mark.parametrize("size,overlap", [(0, 0), (10, 10), (10, 11), (10, -1)])
def test_invalid_settings_raise(size: int, overlap: int) -> None:
    # overlap >= size would never move forward: an endless loop.
    with pytest.raises(ValueError):
        chunk_document(make_document(20), size=size, overlap=overlap)
