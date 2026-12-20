"""Milestone 0.1: one request/response cycle with the Gemini API.

Run from the project root:
    python -m phase0.llm_call "your question"

Structure:
- build_request / parse_interaction: pure functions, unit-tested.
- create_client / generate / stream: the network boundary, tested live only.
- main: wiring for the command line.
"""

import os
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai import types

from phase0.config import ConfigError, GeminiSettings, load_gemini_settings

DEFAULT_SYSTEM_INSTRUCTION = (
    "You are a concise helpdesk assistant for a college. "
    "Answer in at most three sentences. "
    "If you do not know something, say so instead of guessing."
)

# Timeout per HTTP attempt. The SDK expects milliseconds.
REQUEST_TIMEOUT_MS = 30_000

# Retry transient failures (429 rate limit, 5xx server errors) with
# exponential backoff plus jitter: roughly 1s, 2s, 4s between attempts.
# Client errors such as 400/401 are not retried; they will not fix themselves.
RETRY_OPTIONS = types.HttpRetryOptions(
    attempts=4,
    initial_delay=1.0,
    max_delay=16.0,
    exp_base=2.0,
    jitter=1.0,
    http_status_codes=[429, 500, 502, 503, 504],
)


@dataclass(frozen=True)
class LLMResult:
    """What we keep from one completed LLM call."""

    text: str
    input_tokens: int
    output_tokens: int
    thought_tokens: int
    total_tokens: int
    latency_seconds: float


def build_request(
    question: str,
    settings: GeminiSettings,
    *,
    system_instruction: str,
    max_output_tokens: int = 300,
) -> dict[str, Any]:
    """Build the request body for an interactions.create call.

    - `max_output_tokens` caps cost and latency.
    - `thinking_level="low"` keeps billed (but invisible) thought tokens down.
    - `store=False` asks the provider not to retain the interaction; we will
      keep our own conversation history in PostgreSQL later.
    - No `temperature`: current Gemini models ignore it (see docs/learning).
    """
    cleaned_question = question.strip()
    if not cleaned_question:
        raise ValueError("Question is empty; refusing to send an empty prompt.")
    if max_output_tokens <= 0:
        raise ValueError("max_output_tokens must be a positive integer.")

    return {
        "model": settings.chat_model,
        "system_instruction": system_instruction,
        "input": cleaned_question,
        "generation_config": {
            "max_output_tokens": max_output_tokens,
            "thinking_level": "low",
        },
        "store": False,
    }


def _count(usage: Any, attribute: str) -> int:
    """Read an optional token counter; the SDK uses None for 'not reported'."""
    return getattr(usage, attribute, None) or 0


def parse_interaction(interaction: Any, *, latency_seconds: float) -> LLMResult:
    """Extract the answer text and token usage from an SDK Interaction."""
    usage = getattr(interaction, "usage", None)
    return LLMResult(
        text=getattr(interaction, "output_text", None) or "",
        input_tokens=_count(usage, "total_input_tokens"),
        output_tokens=_count(usage, "total_output_tokens"),
        thought_tokens=_count(usage, "total_thought_tokens"),
        total_tokens=_count(usage, "total_tokens"),
        latency_seconds=latency_seconds,
    )


def create_client(settings: GeminiSettings) -> genai.Client:
    """Create a Gemini client with explicit timeout and retry behavior."""
    return genai.Client(
        api_key=settings.api_key,
        http_options=types.HttpOptions(
            timeout=REQUEST_TIMEOUT_MS, retry_options=RETRY_OPTIONS
        ),
    )


def generate(client: genai.Client, request: dict[str, Any]) -> LLMResult:
    """Non-streaming call: wait for the complete answer, then return it."""
    started = time.perf_counter()
    interaction = client.interactions.create(**request)
    return parse_interaction(interaction, latency_seconds=time.perf_counter() - started)


def stream(client: genai.Client, request: dict[str, Any]) -> Iterator[str]:
    """Streaming call: yield text fragments as the server produces them.

    The server sends a sequence of events (server-sent events). Text arrives
    in `step.delta` events whose delta type is "text"; other event types
    (start, completion, thought summaries) carry no answer text.
    """
    for event in client.interactions.create(**request, stream=True):
        if event.event_type == "step.delta" and event.delta.type == "text":
            yield event.delta.text


def _print_result(label: str, result: LLMResult) -> None:
    print(f"\n=== {label} ===")
    print(result.text)
    print(
        f"\n[tokens] input={result.input_tokens} output={result.output_tokens} "
        f"thought={result.thought_tokens} total={result.total_tokens} "
        f"| latency={result.latency_seconds:.2f}s"
    )


def main(argv: list[str]) -> int:
    """Run one non-streaming and one streaming call for the given question."""
    load_dotenv()  # copies .env into os.environ (existing variables win)
    try:
        settings = load_gemini_settings(os.environ)
    except ConfigError as error:
        print(f"Configuration error: {error}", file=sys.stderr)
        return 1

    question = " ".join(argv) or "What is a token in the context of language models?"
    request = build_request(
        question, settings, system_instruction=DEFAULT_SYSTEM_INSTRUCTION
    )
    client = create_client(settings)

    print(f"Model: {settings.chat_model}\nQuestion: {question}")
    _print_result("Non-streaming", generate(client, request))

    print("\n=== Streaming (fragments separated by |) ===")
    started = time.perf_counter()
    first_fragment_at: float | None = None
    for fragment in stream(client, request):
        if first_fragment_at is None:
            first_fragment_at = time.perf_counter() - started
        print(fragment, end="|", flush=True)
    total = time.perf_counter() - started
    if first_fragment_at is not None:
        print(f"\n\n[timing] first fragment after {first_fragment_at:.2f}s, done after {total:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
