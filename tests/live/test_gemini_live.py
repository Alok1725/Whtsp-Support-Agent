"""Live tests against the real Gemini API.

Skipped by default (they consume free-tier quota). Run explicitly:
    python -m pytest -m live

Mocked unit tests prove our code handles SDK-shaped objects; only these prove
the real service, our key and our chosen model actually work together. We
assert on structure (non-empty text, sane token counts), never exact wording,
because LLM output is non-deterministic.
"""

import os

import pytest
from dotenv import load_dotenv

from phase0.config import ConfigError, load_gemini_settings
from phase0.llm_call import (
    DEFAULT_SYSTEM_INSTRUCTION,
    build_request,
    create_client,
    generate,
    stream,
)

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def live_setup():
    load_dotenv()
    try:
        settings = load_gemini_settings(os.environ)
    except ConfigError as error:
        pytest.skip(f"Live test skipped: {error}")
    request = build_request(
        "Reply with one short sentence: what is 2 + 2?",
        settings,
        system_instruction=DEFAULT_SYSTEM_INSTRUCTION,
        max_output_tokens=50,
    )
    return create_client(settings), request


def test_non_streaming_call_returns_text_and_usage(live_setup) -> None:
    client, request = live_setup

    result = generate(client, request)

    assert result.text.strip(), "expected a non-empty answer"
    assert result.input_tokens > 0
    assert result.output_tokens > 0
    assert result.total_tokens >= result.input_tokens + result.output_tokens
    assert result.latency_seconds > 0


def test_streaming_call_yields_text_fragments(live_setup) -> None:
    client, request = live_setup

    fragments = list(stream(client, request))

    assert fragments, "expected at least one streamed fragment"
    assert "".join(fragments).strip()
