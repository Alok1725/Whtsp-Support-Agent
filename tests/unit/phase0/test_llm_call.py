"""Unit tests for the deterministic parts of phase0.llm_call.

The network call itself is not unit-tested (it is non-deterministic and
consumes quota); see tests/live for the real-API test. Here we test what we
send (build_request) and how we read what comes back (parse_interaction),
using fake response objects shaped like the SDK's.
"""

from types import SimpleNamespace

import pytest

from phase0.config import GeminiSettings
from phase0.llm_call import LLMResult, build_request, parse_interaction

SETTINGS = GeminiSettings(
    api_key="unused", chat_model="gemini-test-model", embedding_model="unused"
)


@pytest.mark.unit
def test_build_request_contains_model_instructions_input_and_limits() -> None:
    request = build_request(
        "What are the hostel timings?",
        SETTINGS,
        system_instruction="You are a helpdesk assistant.",
        max_output_tokens=200,
    )

    assert request == {
        "model": "gemini-test-model",
        "system_instruction": "You are a helpdesk assistant.",
        "input": "What are the hostel timings?",
        "generation_config": {"max_output_tokens": 200, "thinking_level": "low"},
        "store": False,
    }


@pytest.mark.unit
def test_build_request_strips_question_whitespace() -> None:
    request = build_request("  hello  ", SETTINGS, system_instruction="x")

    assert request["input"] == "hello"


@pytest.mark.unit
@pytest.mark.parametrize("question", ["", "   ", "\n\t"])
def test_build_request_rejects_empty_question(question: str) -> None:
    # Sending an empty prompt wastes a request against a tight quota.
    with pytest.raises(ValueError, match="empty"):
        build_request(question, SETTINGS, system_instruction="x")


@pytest.mark.unit
def test_build_request_rejects_non_positive_token_limit() -> None:
    with pytest.raises(ValueError, match="max_output_tokens"):
        build_request("hi", SETTINGS, system_instruction="x", max_output_tokens=0)


def make_fake_interaction(text: str | None, usage: object | None) -> SimpleNamespace:
    """Build an object shaped like the SDK's Interaction response."""
    return SimpleNamespace(output_text=text, usage=usage, status="completed")


@pytest.mark.unit
def test_parse_interaction_extracts_text_and_token_usage() -> None:
    usage = SimpleNamespace(
        total_input_tokens=40,
        total_output_tokens=25,
        total_thought_tokens=10,
        total_tokens=75,
    )
    interaction = make_fake_interaction("Hostel gates close at 10 PM.", usage)

    result = parse_interaction(interaction, latency_seconds=0.85)

    assert result == LLMResult(
        text="Hostel gates close at 10 PM.",
        input_tokens=40,
        output_tokens=25,
        thought_tokens=10,
        total_tokens=75,
        latency_seconds=0.85,
    )


@pytest.mark.unit
def test_parse_interaction_treats_missing_counts_as_zero() -> None:
    # The SDK leaves optional counters as None (e.g. no thinking happened).
    usage = SimpleNamespace(
        total_input_tokens=12,
        total_output_tokens=5,
        total_thought_tokens=None,
        total_tokens=17,
    )

    result = parse_interaction(make_fake_interaction("ok", usage), latency_seconds=0.1)

    assert result.thought_tokens == 0


@pytest.mark.unit
def test_parse_interaction_handles_missing_usage_and_text() -> None:
    result = parse_interaction(make_fake_interaction(None, None), latency_seconds=0.2)

    assert result.text == ""
    assert result.total_tokens == 0
