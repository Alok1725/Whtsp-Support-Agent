"""Decide what to say. Only real questions cost an LLM call."""

import logging
from dataclasses import dataclass
from typing import Protocol

from app.llm.base import LLMError
from app.rag.answering import Answer, KnowledgeBaseEmpty

logger = logging.getLogger(__name__)

MAX_QUESTION_CHARACTERS = 500  # Longer ones waste tokens and blur the search.

WELCOME = (
    "Hello! I am the college helpdesk bot. Please type your question, "
    "for example: When do the hostel gates close?"
)
TEXT_ONLY_NOTICE = "Sorry, I can only read text messages. Please type your question."
TOO_LONG = f"Please keep your question under {MAX_QUESTION_CHARACTERS} characters."
NOT_FOUND = (
    "I could not find this in the college documents. "
    "Please try other words, or contact the college office."
)
UNAVAILABLE = "Sorry, I cannot answer questions right now. Please try again later."

_MEDIA_TYPES = frozenset({"image", "audio", "video", "document", "sticker", "location", "contacts"})


@dataclass(frozen=True)
class Failure:
    reason: str
    code: int | None = None


@dataclass(frozen=True)
class Reply:
    text: str
    answer: Answer | None = None  # Set if the LLM answered.
    failure: Failure | None = None  # Set if it should have, but could not.


class Answerer(Protocol):
    async def answer(self, question: str) -> Answer: ...


class Responder:
    def __init__(self, answerer: Answerer | None) -> None:
        self._answerer = answerer

    async def reply(self, message_type: str, text: str | None) -> Reply | None:
        """The reply, or None for messages that need none (such as reactions)."""
        if message_type in _MEDIA_TYPES:
            return Reply(TEXT_ONLY_NOTICE)
        question = (text or "").strip()
        if message_type != "text" or not question:
            return None
        if question.split()[0] == "/start":  # Sent when a user opens a Telegram bot.
            return Reply(WELCOME)
        if len(question) > MAX_QUESTION_CHARACTERS:
            return Reply(TOO_LONG)
        return await self._answer(question)

    async def _answer(self, question: str) -> Reply:
        if self._answerer is None:
            return _unavailable(Failure("GEMINI_API_KEY is not set."))
        try:
            answer = await self._answerer.answer(question)
        except (LLMError, KnowledgeBaseEmpty) as error:
            return _unavailable(Failure(str(error), getattr(error, "code", None)))
        except Exception as error:
            # The message could hold private details, so keep only the type.
            return _unavailable(Failure(f"Answering failed ({type(error).__name__})."))
        if not answer.found:
            return Reply(NOT_FOUND, answer)
        if not answer.sources:
            return Reply(answer.text, answer)
        label = "Source" if len(answer.sources) == 1 else "Sources"
        return Reply(f"{answer.text}\n\n{label}: {', '.join(answer.sources)}", answer)


def _unavailable(failure: Failure) -> Reply:
    logger.error("answering_failed", extra={"reason": failure.reason, "error_code": failure.code})
    return Reply(UNAVAILABLE, failure=failure)
