"""Application settings: safe defaults, validation, and no leaking of values.

`_env_file=None` keeps the developer's real `.env` out of the tests.
"""

import pytest
from pydantic import ValidationError

from app.core.config import Settings

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("APP_NAME", "APP_ENV", "LOG_LEVEL", "WHATSAPP_SENDER",
                 "WHATSAPP_ACCESS_TOKEN", "WHATSAPP_PHONE_NUMBER_ID", "TELEGRAM_BOT_TOKEN", "GEMINI_API_KEY",
                 "GEMINI_CHAT_MODEL", "GEMINI_EMBEDDING_MODEL"):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.security
def test_defaults_are_the_safe_ones() -> None:
    settings = Settings(_env_file=None)
    assert settings.app_env == "production"
    assert settings.log_level == "INFO"


def test_environment_variables_override_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("LOG_LEVEL", "debug")
    settings = Settings(_env_file=None)
    assert settings.app_env == "development"
    assert settings.log_level == "DEBUG"


def test_invalid_environment_name_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "prod")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_env_file_is_read_and_unrelated_keys_are_ignored(tmp_path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("SOME_OTHER_KEY=not-a-real-key\nAPP_ENV=development\n", encoding="utf-8")
    settings = Settings(_env_file=env_file)
    assert settings.app_env == "development"
    assert not hasattr(settings, "some_other_key")


@pytest.mark.security
def test_validation_error_does_not_echo_the_value(monkeypatch: pytest.MonkeyPatch) -> None:
    # A secret pasted into the wrong variable must not end up in the crash output.
    monkeypatch.setenv("LOG_LEVEL", "pasted-secret-123")
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)
    assert "pasted-secret-123" not in str(error.value).lower()
    assert "log_level" in str(error.value)


# --- Choosing the WhatsApp sender ----------------------------------------------


@pytest.mark.security
def test_nothing_is_really_sent_unless_asked_for() -> None:
    # Having credentials isn't enough: the real sender must be chosen explicitly.
    settings = Settings(_env_file=None, whatsapp_access_token="t", whatsapp_phone_number_id="1")
    assert settings.whatsapp_sender == "mock"


@pytest.mark.parametrize("missing", ["whatsapp_access_token", "whatsapp_phone_number_id"])
@pytest.mark.parametrize("blank", [None, "", "  "])
def test_the_real_sender_needs_both_credentials(missing: str, blank: str | None) -> None:
    values = {"whatsapp_access_token": "secret-token", "whatsapp_phone_number_id": "123", missing: blank}
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, whatsapp_sender="meta", **values)
    assert "WHATSAPP_ACCESS_TOKEN" in str(error.value)
    assert "secret-token" not in str(error.value)


def test_the_phone_number_id_must_be_digits() -> None:
    # It becomes part of a URL. A phone number such as "+1 555..." is a likely mistake.
    with pytest.raises(ValidationError):
        Settings(_env_file=None, whatsapp_phone_number_id="+1 555 0100")


# --- Telegram ------------------------------------------------------------------


def test_telegram_is_off_without_a_token() -> None:
    assert Settings(_env_file=None).telegram_bot_token is None
    assert Settings(_env_file=None, telegram_bot_token=" ").telegram_bot_token is None


@pytest.mark.security
@pytest.mark.parametrize("value", ["not-a-token", "123:abc/../x", "123:abc?x=1", "@my_bot"])
def test_a_malformed_telegram_token_is_rejected_without_repeating_it(value: str) -> None:
    # The token becomes part of a URL.
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, telegram_bot_token=value)
    assert value not in str(error.value)
    assert "telegram_bot_token" in str(error.value)


# --- Gemini --------------------------------------------------------------------


def test_gemini_is_off_without_a_key_and_has_default_models() -> None:
    settings = Settings(_env_file=None, gemini_api_key=" ")
    assert settings.gemini_api_key is None
    assert (settings.gemini_chat_model, settings.gemini_embedding_model) == (
        "gemini-3.5-flash-lite", "gemini-embedding-2")


def test_a_blank_model_name_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, gemini_chat_model="")


# --- The staff's key -------------------------------------------------------------------


@pytest.mark.security
@pytest.mark.parametrize("value", ["short-key", "x" * 15, "with a space in it", "nön-ascii-characters"])
def test_a_weak_admin_key_is_rejected_without_repeating_it(value: str) -> None:
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, admin_api_key=value)
    assert value not in str(error.value)


def test_the_admin_endpoints_are_off_without_a_key() -> None:
    assert Settings(_env_file=None).admin_api_key is None
    assert Settings(_env_file=None, admin_api_key=" ").admin_api_key is None
    assert Settings(_env_file=None, admin_api_key="x" * 16).admin_api_key is not None


def test_the_limits_have_safe_defaults_and_cannot_be_switched_off_by_mistake() -> None:
    settings = Settings(_env_file=None)
    assert (settings.user_messages_per_minute, settings.user_questions_per_day, settings.bot_calls_per_day) == (10, 50, 450)
    for name in ("user_messages_per_minute", "user_questions_per_day", "bot_calls_per_day"):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, **{name: 0})
