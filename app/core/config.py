"""Application settings, read from environment variables and `.env`.

Priority, highest first: constructor arguments, environment variables, the
`.env` file, the defaults below. Other keys in `.env` are ignored.
"""

import re
from typing import Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


# The bot's database user. Migration 0013 creates it and lists its rights.
BOT_ROLE = "support_app"


class Settings(BaseSettings):
    """Validated configuration. An invalid value stops the app at startup."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # Never repeat a rejected value in the error: it could be a secret
        # pasted into the wrong variable.
        hide_input_in_errors=True,
    )

    app_name: str = "WhatsApp Support Agent"
    # Secure by default: forgetting to set APP_ENV must not expose dev features.
    app_env: Literal["development", "test", "production"] = "production"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    # One set of variables is shared with docker-compose.yml, so the password
    # is written in only one place. 127.0.0.1 rather than "localhost", which
    # may resolve to IPv6 first while the container listens on IPv4 only.
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    postgres_db: str = "support"
    postgres_user: str = "support"
    # The owner of the tables: for migrations and loading documents. The bot uses BOT_ROLE.
    postgres_password: SecretStr | None = None
    postgres_app_password: SecretStr | None = None

    # Without a key the bot runs, but says that it can't answer questions.
    gemini_api_key: SecretStr | None = None
    gemini_chat_model: str = Field(default="gemini-3.5-flash-lite", min_length=1)
    # After changing it, run scripts.ingest: vectors of two models can't be compared.
    gemini_embedding_model: str = Field(default="gemini-embedding-2", min_length=1)

    # See services/limits.py. Gemini's free tier allows 500 chat calls a day.
    user_messages_per_minute: int = Field(default=10, ge=1)
    user_questions_per_day: int = Field(default=50, ge=1)
    bot_calls_per_day: int = Field(default=450, ge=1)

    # The webhook stays closed until both are set.
    whatsapp_verify_token: SecretStr | None = None  # Chosen by us, entered at Meta.
    whatsapp_app_secret: SecretStr | None = None  # Issued by Meta, signs deliveries.

    # Sending real messages must be asked for; credentials alone don't enable it.
    whatsapp_sender: Literal["mock", "meta"] = "mock"
    whatsapp_access_token: SecretStr | None = None
    # Meta's ID of our number, not the number itself. It becomes part of a URL.
    whatsapp_phone_number_id: str | None = Field(default=None, pattern=r"^[0-9]+$")

    # Issued by @BotFather. Setting it switches the Telegram channel on.
    telegram_bot_token: SecretStr | None = None

    # Chosen by us. Setting it switches the staff's endpoints (/admin) on.
    admin_api_key: SecretStr | None = None

    @property
    def database_url(self) -> URL | None:
        """The owner's SQLAlchemy URL, or None when no password is configured."""
        return self._database_url(self.postgres_user, self.postgres_password)

    @property
    def bot_database_url(self) -> URL | None:
        """The URL with few rights. Without its password None, never the owner's instead."""
        return self._database_url(BOT_ROLE, self.postgres_app_password)

    def _database_url(self, user: str, password: SecretStr | None) -> URL | None:
        if password is None:
            return None
        # URL.create escapes special characters and masks the password when printed.
        return URL.create(
            "postgresql+asyncpg",
            username=user,
            password=password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )

    @model_validator(mode="after")
    def _real_sender_has_credentials(self) -> Self:
        if self.whatsapp_sender == "meta" and not (
            self.whatsapp_access_token and self.whatsapp_phone_number_id
        ):
            raise ValueError(
                "WHATSAPP_SENDER=meta needs WHATSAPP_ACCESS_TOKEN and WHATSAPP_PHONE_NUMBER_ID"
            )
        return self

    @field_validator("whatsapp_phone_number_id", mode="before")
    @classmethod
    def _blank_id_means_missing(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator(
        "postgres_password",
        "postgres_app_password",
        "gemini_api_key",
        "whatsapp_verify_token",
        "whatsapp_app_secret",
        "whatsapp_access_token",
        "telegram_bot_token",
        "admin_api_key",
    )
    @classmethod
    def _blank_means_missing(cls, value: SecretStr | None) -> SecretStr | None:
        # An empty secret must never count as a configured one.
        return value if value and value.get_secret_value().strip() else None

    @field_validator("telegram_bot_token")
    @classmethod
    def _telegram_token_fits_a_url(cls, value: SecretStr | None) -> SecretStr | None:
        # It becomes part of every request's URL.
        if value and not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", value.get_secret_value()):
            raise ValueError("not a bot token; expected <digits>:<letters>, as @BotFather sends it")
        return value

    @field_validator("admin_api_key")
    @classmethod
    def _admin_key_is_long_enough(cls, value: SecretStr | None) -> SecretStr | None:
        # The endpoints may be public, for example through ngrok.
        if value and not re.fullmatch(r"[!-~]{16,}", value.get_secret_value()):
            raise ValueError("use at least 16 letters, digits or symbols, without spaces")
        return value

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_case_level(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value
