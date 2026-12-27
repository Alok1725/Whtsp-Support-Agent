"""Google Gemini. The only module that knows the Gemini SDK.

The SDK raises three unrelated families of errors: its own for chat, another for
embeddings, and raw network errors. All become `LLMError` here. The SDK itself
retries rate limits and server errors.
"""

import logging
from collections.abc import Awaitable, Sequence
from typing import Any

import httpx2
from google import genai
from google.genai import types

from app.database.models import EMBEDDING_DIMENSIONS
from app.llm.base import Generation, LLMError

logger = logging.getLogger(__name__)

TIMEOUT_MS = 20_000  # Per attempt.
ATTEMPTS = 3
BATCH_SIZE = 20  # Texts per request. The free quota counts texts, not requests.
MAX_OUTPUT_TOKENS = 800  # Quotes and answer. If cut off, the JSON is invalid.


class Gemini:
    def __init__(
        self,
        api_key: str,
        *,
        chat_model: str,
        embedding_model: str,
        transport: httpx2.AsyncBaseTransport | None = None,
        retry_delay: float = 1.0,
    ) -> None:
        self.chat_model = chat_model
        self.embedding_model = embedding_model
        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=TIMEOUT_MS,
                retry_options=types.HttpRetryOptions(
                    attempts=ATTEMPTS,
                    initial_delay=retry_delay,
                    exp_base=2.0,
                    jitter=retry_delay,
                    http_status_codes=[429, 500, 502, 503, 504],
                ),
                async_client_args={"transport": transport} if transport else None,
            ),
        ).aio

    async def close(self) -> None:
        await self._client.aclose()

    # gemini-embedding-2 is told the task by a text prefix. Questions and
    # documents get different ones (asymmetric retrieval).

    async def embed_queries(self, questions: Sequence[str]) -> list[list[float]]:
        """One request, but each question counts towards the quota."""
        return await self._embed([f"task: search result | query: {text}" for text in questions])

    async def embed_documents(self, passages: Sequence[tuple[str, str]]) -> list[list[float]]:
        texts = [f"title: {title} | text: {text}" for title, text in passages]
        vectors: list[list[float]] = []
        for start in range(0, len(texts), BATCH_SIZE):
            vectors += await self._embed(texts[start : start + BATCH_SIZE])
        return vectors

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        response = await _call(
            "embedding",
            self._client.models.embed_content(
                model=self.embedding_model,
                # One Content per text. A plain list would give one joint vector.
                contents=[types.Content(parts=[types.Part.from_text(text=t)]) for t in texts],
                config=types.EmbedContentConfig(output_dimensionality=EMBEDDING_DIMENSIONS),
            ),
        )
        vectors = [list(embedding.values or []) for embedding in response.embeddings or []]
        if len(vectors) != len(texts) or any(len(v) != EMBEDDING_DIMENSIONS for v in vectors):
            raise LLMError("Gemini embedding returned an unexpected number or size of vectors.")
        return vectors

    async def generate(
        self, system_instruction: str, prompt: str, *, schema: dict[str, Any]
    ) -> Generation:
        interaction = await _call(
            "chat",
            self._client.interactions.create(
                model=self.chat_model,
                system_instruction=system_instruction,
                input=prompt,
                generation_config={
                    "max_output_tokens": MAX_OUTPUT_TOKENS,
                    "thinking_level": "low",
                },
                response_format={
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": schema,
                },
                store=False,  # Ask Google not to keep the conversation.
            ),
        )
        text = (interaction.output_text or "").strip()
        if interaction.status != "completed":
            logger.warning("llm_answer_incomplete", extra={"llm_status": str(interaction.status)})
        if not text:
            raise LLMError("Gemini chat returned an empty answer.")
        usage = interaction.usage
        return Generation(
            text=text,
            input_tokens=getattr(usage, "total_input_tokens", None) or 0,
            output_tokens=getattr(usage, "total_output_tokens", None) or 0,
            thought_tokens=getattr(usage, "total_thought_tokens", None) or 0,
        )


async def _call(operation: str, request: Awaitable[Any]) -> Any:
    """Await one SDK call and turn whatever it raises into LLMError."""
    try:
        return await request
    except Exception as error:
        # Chat errors carry the HTTP status in `status_code`, embedding errors in `code`.
        codes = (getattr(error, "status_code", None), getattr(error, "code", None))
        code = next((value for value in codes if isinstance(value, int)), None)
        detail = f"HTTP {code}" if code else type(error).__name__
        # "from None": the original message can repeat what we sent.
        raise LLMError(f"Gemini {operation} failed ({detail}).", code=code) from None
