"""Live test: real Gemini embeddings (one API request). Run: pytest -m live

Verifies the documented behaviors our code depends on, against the real API:
one vector per wrapped text (no aggregation), requested dimensions, and
automatic normalization at reduced dimensions.
"""

import os

import numpy as np
import pytest
from dotenv import load_dotenv

from phase0.config import ConfigError, load_gemini_settings
from phase0.embeddings import EmbeddingCache, embed_texts, format_for_similarity
from phase0.llm_call import create_client

pytestmark = pytest.mark.live


def test_real_embeddings_are_separate_sized_and_normalized(tmp_path) -> None:
    load_dotenv()
    try:
        settings = load_gemini_settings(os.environ)
    except ConfigError as error:
        pytest.skip(f"Live test skipped: {error}")
    texts = [
        format_for_similarity("Library opens at 8 AM."),
        format_for_similarity("Exam results are published online."),
    ]

    vectors = embed_texts(
        create_client(settings), texts,
        model=settings.embedding_model, dimensions=768,
        cache=EmbeddingCache(tmp_path / "cache.json"),  # fresh: forces a real call
    )

    assert vectors.shape == (2, 768)
    np.testing.assert_allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-3)
    assert not np.allclose(vectors[0], vectors[1]), "texts were aggregated"
