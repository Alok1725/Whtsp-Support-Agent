"""Application settings, read from environment variables and `.env`.

Priority, highest first: constructor arguments, environment variables, the
`.env` file, the defaults below. Only settings the app actually uses are
declared; other keys in `.env` (such as GEMINI_API_KEY) are ignored for now.
"""

from typing import Literal

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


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
    postgres_password: SecretStr | None = None

    # The webhook stays closed until both are set.
    whatsapp_verify_token: SecretStr | None = None  # Chosen by us, entered at Meta.
    whatsapp_app_secret: SecretStr | None = None  # Issued by Meta, signs deliveries.

    @property
    def database_url(self) -> URL | None:
        """The SQLAlchemy URL, or None when no password is configured."""
        if self.postgres_password is None:
            return None
        # URL.create escapes special characters and masks the password when printed.
        return URL.create(
            "postgresql+asyncpg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )

    @field_validator("postgres_password", "whatsapp_verify_token", "whatsapp_app_secret")
    @classmethod
    def _blank_means_missing(cls, value: SecretStr | None) -> SecretStr | None:
        # An empty secret must never count as a configured one.
        return value if value and value.get_secret_value().strip() else None

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_case_level(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value
