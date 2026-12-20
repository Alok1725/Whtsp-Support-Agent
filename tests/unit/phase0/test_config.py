"""Unit tests for phase0.config: settings loading and validation."""

import pytest

from phase0.config import ConfigError, GeminiSettings, load_gemini_settings

VALID_ENV = {
    "GEMINI_API_KEY": "test-key-not-real-123",
    "GEMINI_CHAT_MODEL": "gemini-test-model",
    "GEMINI_EMBEDDING_MODEL": "gemini-embedding-test",
}


@pytest.mark.unit
def test_loads_settings_from_valid_environment() -> None:
    settings = load_gemini_settings(VALID_ENV)

    assert settings == GeminiSettings(
        api_key="test-key-not-real-123",
        chat_model="gemini-test-model",
        embedding_model="gemini-embedding-test",
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    "missing_name", ["GEMINI_API_KEY", "GEMINI_CHAT_MODEL", "GEMINI_EMBEDDING_MODEL"]
)
def test_missing_required_variable_raises_config_error(missing_name: str) -> None:
    env = {k: v for k, v in VALID_ENV.items() if k != missing_name}

    with pytest.raises(ConfigError, match=missing_name):
        load_gemini_settings(env)


@pytest.mark.unit
@pytest.mark.parametrize("blank_value", ["", "   "])
def test_blank_api_key_is_treated_as_missing(blank_value: str) -> None:
    # `GEMINI_API_KEY=` in .env yields an empty string, not an absent variable.
    env = {**VALID_ENV, "GEMINI_API_KEY": blank_value}

    with pytest.raises(ConfigError, match="GEMINI_API_KEY"):
        load_gemini_settings(env)


@pytest.mark.unit
def test_surrounding_whitespace_is_stripped() -> None:
    env = {**VALID_ENV, "GEMINI_CHAT_MODEL": "  gemini-test-model \n"}

    assert load_gemini_settings(env).chat_model == "gemini-test-model"


@pytest.mark.unit
@pytest.mark.security
def test_api_key_never_appears_in_repr_or_str() -> None:
    # Settings objects end up in logs and tracebacks; the key must not.
    settings = load_gemini_settings(VALID_ENV)

    assert "test-key-not-real-123" not in repr(settings)
    assert "test-key-not-real-123" not in str(settings)


@pytest.mark.unit
@pytest.mark.security
def test_error_message_does_not_leak_other_values() -> None:
    env = {"GEMINI_API_KEY": "secret-value-xyz"}  # chat model missing

    with pytest.raises(ConfigError) as error:
        load_gemini_settings(env)

    assert "secret-value-xyz" not in str(error.value)
