"""What the app needs from a language model, whichever provider supplies it."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol


class LLMError(Exception):
    """The provider failed. The message holds no user text and no secrets."""

    def __init__(self, message: str, *, code: int | None = None) -> None:
        super().__init__(message)
        self.code = code  # HTTP status, or None if there was no usable answer.


@dataclass(frozen=True)
class Generation:
    text: str
    input_tokens: int
    output_tokens: int
    thought_tokens: int  # Hidden reasoning, also billed.


class LanguageModel(Protocol):
    """Every method raises LLMError if the provider fails."""

    chat_model: str
    embedding_model: str

    async def embed_documents(self, passages: Sequence[tuple[str, str]]) -> list[list[float]]:
        """One vector per (title, text), in the same order."""
        ...

    async def embed_queries(self, questions: Sequence[str]) -> list[list[float]]: ...

    async def generate(
        self, system_instruction: str, prompt: str, *, schema: dict[str, Any]
    ) -> Generation:
        """The text should be JSON in the shape of `schema`, but check it."""
        ...

    async def close(self) -> None: ...
