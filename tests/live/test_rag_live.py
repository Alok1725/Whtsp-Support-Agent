"""Live test of the whole query phase (2 chat calls, about 4 embeddings).

Run: pytest -m live. Uses a two-chunk index to spend as little quota as possible.
"""

import os

import pytest
from dotenv import load_dotenv

from phase0.chunking import Chunk
from phase0.config import ConfigError, load_gemini_settings
from phase0.embeddings import EmbeddingCache
from phase0.llm_call import create_client
from phase0.rag import DIMENSIONS, answer_question
from phase0.retrieval import build_index

pytestmark = pytest.mark.live

CHUNKS = [
    Chunk("hostel#0", "hostel", "Hostel Rules", "The hostel gates close at 10:47 PM."),
    Chunk("library#0", "library", "Library", "Overdue books cost Rs. 2 per day."),
]


def test_answers_from_evidence_and_abstains_without_it(tmp_path) -> None:
    load_dotenv()
    try:
        settings = load_gemini_settings(os.environ)
    except ConfigError as error:
        pytest.skip(f"Live test skipped: {error}")
    client = create_client(settings)
    cache = EmbeddingCache(tmp_path / "cache.json")
    index = build_index(
        client, CHUNKS, model=settings.embedding_model, dimensions=DIMENSIONS, cache=cache
    )

    known = answer_question(
        client, "What time is the dorm locked at night?", index, settings, cache=cache, k=2
    )
    unknown = answer_question(
        client, "Who is the college principal?", index, settings, cache=cache, k=2
    )

    # 10:47 is an unusual value: the model can only know it from our chunk.
    assert known.retrieved[0].chunk.chunk_id == "hostel#0"
    assert known.found and "10:47" in known.text
    assert not unknown.found
