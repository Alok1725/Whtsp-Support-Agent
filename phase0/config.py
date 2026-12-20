"""Settings for the Phase 0 scripts, loaded from environment variables.

Loading is a pure function of a mapping (dependency injection): scripts pass
`os.environ` after loading `.env`, while tests pass a plain dict. That keeps
tests independent of the developer's real configuration and secrets.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field


class ConfigError(Exception):
    """Raised when required configuration is missing or invalid."""


@dataclass(frozen=True)
class GeminiSettings:
    """Validated Gemini configuration.

    `repr=False` on the key means it never appears when the object is printed,
    logged, or shown in a traceback.
    """

    api_key: str = field(repr=False)
    chat_model: str
    embedding_model: str


def _require(env: Mapping[str, str], name: str) -> str:
    """Return a stripped, non-empty variable, or raise ConfigError naming it.

    The error names the variable but never echoes any value.
    """
    value = env.get(name, "").strip()
    if not value:
        raise ConfigError(
            f"Required environment variable {name} is missing or empty. "
            "Set it in your .env file (see .env.example)."
        )
    return value


def load_gemini_settings(env: Mapping[str, str]) -> GeminiSettings:
    """Build GeminiSettings from an environment mapping, validating each field."""
    return GeminiSettings(
        api_key=_require(env, "GEMINI_API_KEY"),
        chat_model=_require(env, "GEMINI_CHAT_MODEL"),
        embedding_model=_require(env, "GEMINI_EMBEDDING_MODEL"),
    )
