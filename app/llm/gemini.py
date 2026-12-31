"""Google Gemini. The only module that knows the Gemini SDK.

The SDK raises three unrelated families of errors: its own for chat, another for
embeddings, and raw network errors. All become `LLMError` here.

The SDK's own retries are switched off. For chat they wait as long as Google asks,
without a limit and without a log line, so the user would wait for half a minute.
"""

import asyncio
import logging
import random
import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

import httpx2
from google import genai
from google.genai import types

from app.database.models import EMBEDDING_DIMENSIONS
from app.llm.base import Generation, LLMError

logger = logging.getLogger(__name__)

TOTAL_SECONDS = 20.0  # For all attempts of one call together, with the waits.
ATTEMPT_SECONDS = 10.0  # For each one, so that a hanging attempt leaves time for another.
RETRY_DELAYS = (1.0, 2.0, 4.0)  # Up to half of each is added, so that callers spread out.
ATTEMPTS = len(RETRY_DELAYS) + 1
QUOTA = 429
_RETRIED = {QUOTA, 500, 502, 503, 504}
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
        total_seconds: float = TOTAL_SECONDS,
        attempt_seconds: float = ATTEMPT_SECONDS,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.chat_model = chat_model
        self.embedding_model = embedding_model
        self._total_seconds, self._attempt_seconds = total_seconds, attempt_seconds
        self._sleep = sleep
        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=round(total_seconds * 1000),  # A second net: `_call` stops first.
                retry_options=types.HttpRetryOptions(attempts=1),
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
        response = await self._call(
            "embedding",
            lambda: self._client.models.embed_content(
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
        interaction = await self._call(
            "chat",
            lambda: self._client.interactions.create(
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

    async def _call(self, operation: str, request: Callable[[], Awaitable[Any]]) -> Any:
        """Send a request, again if that can help and there is time. Raises LLMError."""
        clock = asyncio.get_running_loop().time
        deadline = clock() + self._total_seconds
        for attempt, delay in enumerate((*RETRY_DELAYS, None), start=1):
            started = time.perf_counter()
            try:
                async with asyncio.timeout_at(min(deadline, clock() + self._attempt_seconds)):
                    result = await request()
            except Exception as error:
                code, asked = _status(error), _retry_after(error)
                wait = None
                if delay is not None and (code in _RETRIED or _is_unanswered(error)):
                    wait = delay + random.uniform(0, delay / 2)
                    # A quota comes back when Google says. An overload can end sooner.
                    if code == QUOTA and asked:
                        wait = asked
                    if clock() + wait >= deadline:
                        wait = None
                logger.warning(
                    "llm_attempt_failed",
                    extra={
                        "operation": operation,
                        "attempt": attempt,
                        "error_code": code,
                        "error_type": type(error).__name__,
                        "duration_ms": round((time.perf_counter() - started) * 1000),
                        "retry_after_s": asked,
                        "wait_s": None if wait is None else round(wait, 1),
                    },
                )
                if wait is None:
                    detail = f"HTTP {code}" if code else type(error).__name__
                    # "from None": the original message can repeat what we sent.
                    raise LLMError(f"Gemini {operation} failed ({detail}).", code=code) from None
            else:
                if attempt > 1:
                    logger.info(
                        "llm_retry_succeeded", extra={"operation": operation, "attempt": attempt}
                    )
                return result
            await self._sleep(wait)


def _status(error: Exception) -> int | None:
    # Chat errors carry the HTTP status in `status_code`, embedding errors in `code`.
    codes = (getattr(error, "status_code", None), getattr(error, "code", None))
    return next((value for value in codes if isinstance(value, int)), None)


def _retry_after(error: Exception) -> int | None:
    """The seconds that Google asks us to wait. Its other form, a date, is ignored."""
    value = getattr(getattr(error, "response", None), "headers", {}).get("retry-after", "")
    return int(value) if value.isdecimal() else None


def _is_unanswered(error: Exception) -> bool:
    """Our time limit, or a network error. For chat, the SDK wraps the latter."""
    return isinstance(error, (TimeoutError, httpx2.TransportError)) or isinstance(
        error.__cause__, httpx2.TransportError
    )
