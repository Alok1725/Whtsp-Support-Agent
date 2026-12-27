"""What the bot can say, and the shape of a reply."""

from dataclasses import dataclass
from typing import Protocol

from app.llm.base import Generation
from app.rag.retrieval import Passage

MAX_QUESTION_CHARACTERS = 500  # Longer ones waste tokens and blur the search.
MEDIA_TYPES = frozenset({"image", "audio", "video", "document", "sticker", "location", "contacts"})

WELCOME = (
    "Hello! I am the college helpdesk bot. Please type your question, "
    "for example: When do the hostel gates close?"
)
GREETING = "Hello! What would you like to know about the college?"
YOU_ARE_WELCOME = "You are welcome! Feel free to ask another question."
NO_HUMAN_YET = (
    "I cannot connect you to a person. Please contact the college office directly. "
    "I can answer questions from the college documents."
)
TEXT_ONLY_NOTICE = "Sorry, I can only read text messages. Please type your question."
TOO_LONG = f"Please keep your question under {MAX_QUESTION_CHARACTERS} characters."
NOT_FOUND = (
    "I could not find this in the college documents. "
    "Please try other words, or contact the college office."
)
UNAVAILABLE = "Sorry, I cannot answer questions right now. Please try again later."


@dataclass(frozen=True)
class Answer:
    """How the LLM's answer was made, so that a wrong one can be explained."""

    found: bool
    sources: list[str]  # Titles of the cited documents.
    passages: list[Passage]
    generation: Generation
    chat_model: str


@dataclass(frozen=True)
class Failure:
    reason: str
    code: int | None = None


@dataclass(frozen=True)
class Reply:
    text: str
    intent: str | None = None  # None if the message was not classified.
    answer: Answer | None = None  # Set if the LLM answered.
    failure: Failure | None = None  # Set if it should have, but could not.
    duration_ms: int = 0


class Responder(Protocol):
    async def reply(self, message_type: str, text: str | None) -> Reply | None:
        """None means: send nothing."""
        ...
