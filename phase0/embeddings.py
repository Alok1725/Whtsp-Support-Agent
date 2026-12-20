"""Generating text embeddings with Gemini, with a content-hash cache.

Key facts from the official docs (verified 2026-12-21) that shape this code:
- gemini-embedding-2 uses TEXT PREFIXES for the task (task_type is not
  supported), e.g. "task: sentence similarity | query: {content}".
- Passing a plain list of strings returns ONE aggregated embedding; each text
  must be wrapped in its own types.Content to get one vector per text.
- Truncated dimensions (e.g. 768) are auto-normalized by gemini-embedding-2.
- The free tier allows 1,000 embedding requests/day, so unchanged text is
  never re-embedded: vectors are cached by a hash of (model, dims, text).
"""

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
from google.genai import types

DEFAULT_BATCH_SIZE = 20  # texts per request; the docs state no maximum


class EmbeddingError(Exception):
    """Raised when the embedding API returns an unusable result."""


# --- Task-prefix formatting (formats quoted from the official docs) ----------


def format_for_similarity(text: str) -> str:
    """Symmetric task: comparing sentences with each other."""
    return f"task: sentence similarity | query: {text}"


def format_query(text: str) -> str:
    """Asymmetric retrieval: the user's search question."""
    return f"task: search result | query: {text}"


def format_document(text: str, title: str | None = None) -> str:
    """Asymmetric retrieval: a passage that may answer a query."""
    return f"title: {title or 'none'} | text: {text}"


# --- Cache ---------------------------------------------------------------------


class EmbeddingCache:
    """A JSON file mapping hash(model, dims, text) -> vector.

    The key includes model and dimensions because vectors from different
    models or sizes live in incompatible spaces and must never be mixed.
    """

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._entries: dict[str, list[float]] = (
            json.loads(self._path.read_text(encoding="utf-8"))
            if self._path.exists()
            else {}
        )

    @staticmethod
    def _key(model: str, dimensions: int, text: str) -> str:
        return hashlib.sha256(f"{model}|{dimensions}|{text}".encode()).hexdigest()

    def get(self, model: str, dimensions: int, text: str) -> list[float] | None:
        return self._entries.get(self._key(model, dimensions, text))

    def put(self, model: str, dimensions: int, text: str, vector: list[float]) -> None:
        self._entries[self._key(model, dimensions, text)] = vector

    def save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(self._entries), encoding="utf-8")


# --- Embedding -------------------------------------------------------------------


def _request_embeddings(
    client: Any, texts: Sequence[str], *, model: str, dimensions: int
) -> list[list[float]]:
    """One API call returning one vector per text (in the same order)."""
    response = client.models.embed_content(
        model=model,
        # One Content per text -> separate embeddings (not one aggregate).
        contents=[types.Content(parts=[types.Part.from_text(text=t)]) for t in texts],
        config=types.EmbedContentConfig(output_dimensionality=dimensions),
    )
    vectors = [list(embedding.values) for embedding in response.embeddings]
    if len(vectors) != len(texts):
        raise EmbeddingError(
            f"Embedding API returned {len(vectors)} vectors, expected {len(texts)}. "
            "Inputs may have been aggregated into a single embedding."
        )
    return vectors


def embed_texts(
    client: Any,
    texts: Sequence[str],
    *,
    model: str,
    dimensions: int,
    cache: EmbeddingCache,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> np.ndarray:
    """Return an (n, dimensions) array of embeddings, one row per text.

    Texts already in the cache cost nothing; the rest are sent in batches.
    Texts should already carry their task prefix (see format_* functions).
    """
    if any(not text.strip() for text in texts):
        raise ValueError("Cannot embed empty text.")

    missing = list(dict.fromkeys(  # unique, order-preserving
        text for text in texts if cache.get(model, dimensions, text) is None
    ))
    for start in range(0, len(missing), batch_size):
        batch = missing[start : start + batch_size]
        vectors = _request_embeddings(client, batch, model=model, dimensions=dimensions)
        for text, vector in zip(batch, vectors):
            cache.put(model, dimensions, text, vector)
        cache.save()  # per batch: a later failure must not discard paid-for work

    return np.array([cache.get(model, dimensions, text) for text in texts])
