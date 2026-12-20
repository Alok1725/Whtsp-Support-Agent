"""Unit tests for phase0.embeddings, using a fake Gemini client.

The fake records every call, so we can assert what would have been sent to
the API (and, just as important, when nothing is sent because of the cache).
"""

from types import SimpleNamespace

import numpy as np
import pytest

from phase0.embeddings import (
    EmbeddingCache,
    EmbeddingError,
    embed_texts,
    format_document,
    format_query,
    format_for_similarity,
)

MODEL = "gemini-embedding-test"


class FakeEmbeddingClient:
    """Mimics client.models.embed_content; returns one vector per Content.

    The vector for a text is derived from its length, so tests can predict it.
    """

    def __init__(self, vectors_per_call: int | None = None) -> None:
        self.calls: list[dict] = []
        self._vectors_per_call = vectors_per_call  # force a wrong count
        self.models = SimpleNamespace(embed_content=self._embed_content)

    def _embed_content(self, *, model, contents, config):
        texts = [content.parts[0].text for content in contents]
        self.calls.append({"model": model, "texts": texts, "config": config})
        count = self._vectors_per_call or len(texts)
        return SimpleNamespace(
            embeddings=[
                SimpleNamespace(values=[float(len(texts[i % len(texts)])), 1.0])
                for i in range(count)
            ]
        )


# --- Task-prefix formatting (formats verified against official docs) ---------


@pytest.mark.unit
def test_format_for_similarity() -> None:
    assert (
        format_for_similarity("hostel curfew")
        == "task: sentence similarity | query: hostel curfew"
    )


@pytest.mark.unit
def test_format_query_for_retrieval() -> None:
    assert format_query("hostel fee?") == "task: search result | query: hostel fee?"


@pytest.mark.unit
def test_format_document_with_and_without_title() -> None:
    assert format_document("Gates close at 10 PM.", title="Hostel Rules") == (
        "title: Hostel Rules | text: Gates close at 10 PM."
    )
    assert format_document("Gates close at 10 PM.") == (
        "title: none | text: Gates close at 10 PM."
    )


# --- Cache ---------------------------------------------------------------------


@pytest.mark.unit
def test_cache_miss_returns_none(tmp_path) -> None:
    cache = EmbeddingCache(tmp_path / "cache.json")

    assert cache.get(MODEL, 768, "text") is None


@pytest.mark.unit
def test_cache_round_trip_and_persistence(tmp_path) -> None:
    path = tmp_path / "cache.json"
    cache = EmbeddingCache(path)
    cache.put(MODEL, 768, "text", [0.1, 0.2])
    cache.save()

    reloaded = EmbeddingCache(path)  # simulates a new run of the script

    assert reloaded.get(MODEL, 768, "text") == [0.1, 0.2]


@pytest.mark.unit
def test_cache_key_includes_model_and_dimensions(tmp_path) -> None:
    # Vectors from different models/sizes live in incompatible spaces.
    cache = EmbeddingCache(tmp_path / "cache.json")
    cache.put(MODEL, 768, "text", [0.1, 0.2])

    assert cache.get("another-model", 768, "text") is None
    assert cache.get(MODEL, 1536, "text") is None


# --- embed_texts -----------------------------------------------------------------


@pytest.mark.unit
def test_embed_texts_returns_one_row_per_text_in_order(tmp_path) -> None:
    client = FakeEmbeddingClient()

    vectors = embed_texts(
        client, ["a", "bbb"], model=MODEL, dimensions=768,
        cache=EmbeddingCache(tmp_path / "c.json"),
    )

    np.testing.assert_array_equal(vectors, np.array([[1.0, 1.0], [3.0, 1.0]]))


@pytest.mark.unit
def test_embed_texts_sends_one_content_per_text_with_dimensions(tmp_path) -> None:
    client = FakeEmbeddingClient()

    embed_texts(
        client, ["a", "bbb"], model=MODEL, dimensions=768,
        cache=EmbeddingCache(tmp_path / "c.json"),
    )

    assert len(client.calls) == 1
    assert client.calls[0]["model"] == MODEL
    assert client.calls[0]["texts"] == ["a", "bbb"]
    assert client.calls[0]["config"].output_dimensionality == 768


@pytest.mark.unit
def test_cached_texts_are_not_sent_again(tmp_path) -> None:
    cache = EmbeddingCache(tmp_path / "c.json")
    client = FakeEmbeddingClient()
    embed_texts(client, ["a", "bbb"], model=MODEL, dimensions=768, cache=cache)

    vectors = embed_texts(
        client, ["bbb", "cc", "a"], model=MODEL, dimensions=768, cache=cache
    )

    assert len(client.calls) == 2
    assert client.calls[1]["texts"] == ["cc"]  # only the new text hits the API
    np.testing.assert_array_equal(vectors[:, 0], [3.0, 2.0, 1.0])  # order kept


@pytest.mark.unit
def test_fully_cached_request_makes_no_api_call(tmp_path) -> None:
    cache = EmbeddingCache(tmp_path / "c.json")
    client = FakeEmbeddingClient()
    embed_texts(client, ["a"], model=MODEL, dimensions=768, cache=cache)

    embed_texts(client, ["a"], model=MODEL, dimensions=768, cache=cache)

    assert len(client.calls) == 1


@pytest.mark.unit
def test_wrong_number_of_vectors_raises(tmp_path) -> None:
    # Guards against the documented aggregation behavior: if inputs are not
    # wrapped correctly, the API returns ONE vector for many texts.
    client = FakeEmbeddingClient(vectors_per_call=1)

    with pytest.raises(EmbeddingError, match="expected 3"):
        embed_texts(
            client, ["a", "b", "c"], model=MODEL, dimensions=768,
            cache=EmbeddingCache(tmp_path / "c.json"),
        )


@pytest.mark.unit
def test_empty_text_is_rejected(tmp_path) -> None:
    with pytest.raises(ValueError, match="empty"):
        embed_texts(
            FakeEmbeddingClient(), ["ok", "  "], model=MODEL, dimensions=768,
            cache=EmbeddingCache(tmp_path / "c.json"),
        )


@pytest.mark.unit
def test_large_inputs_are_split_into_batches(tmp_path) -> None:
    client = FakeEmbeddingClient()
    texts = [f"text {i}" for i in range(45)]

    vectors = embed_texts(
        client, texts, model=MODEL, dimensions=768,
        cache=EmbeddingCache(tmp_path / "c.json"), batch_size=20,
    )

    assert [len(call["texts"]) for call in client.calls] == [20, 20, 5]
    assert vectors.shape == (45, 2)
