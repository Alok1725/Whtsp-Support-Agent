"""What the bot can say, and the shape of a reply."""

from dataclasses import dataclass
from typing import Literal, Protocol

from app.llm.base import Generation
from app.rag.grounding import Verdict
from app.rag.retrieval import Passage
from app.services.history import Context, LimitKind

EscalationReason = Literal["user_request", "unconfirmed"]

MAX_QUESTION_CHARACTERS = 500  # Longer ones waste tokens and blur the search.
MEDIA_TYPES = frozenset({"image", "audio", "video", "document", "sticker", "location", "contacts"})

WELCOME = (
    "Hello! I am the college helpdesk bot. Please type your question, "
    "for example: When do the hostel gates close?"
)
GREETING = "Hello! What would you like to know about the college?"
YOU_ARE_WELCOME = "You are welcome! Feel free to ask another question."
TEXT_ONLY_NOTICE = "Sorry, I can only read text messages. Please type your question."
TOO_LONG = f"Please keep your question under {MAX_QUESTION_CHARACTERS} characters."
NOT_FOUND = (
    "I could not find this in the college documents. "
    "Please try other words, or contact the college office."
)
UNCONFIRMED = "I found related information, but could not confirm an answer."
PARTIAL_NOTE = "This may be incomplete: I did not find everything you asked about."
# Added by the inbox, which knows whether the case was saved.
PASSED_ON = "I have passed your request on to the college staff. They will reply in this chat."
ALREADY_PASSED_ON = (
    "Your request is already with the college staff. They will reply in this chat, "
    "and can see your new messages too."
)
NOT_PASSED_ON = "I could not reach the college staff. Please contact the college office directly."
OFFER_HUMAN = 'If you need a person, reply "human" and I will pass this on to the college staff.'
FROM_STAFF = "Reply from the college staff:"
UNAVAILABLE = "Sorry, I cannot answer questions right now. Please try again later."
TOO_FAST = "You are sending messages too quickly. Please wait a minute, then ask again."
_ASK_A_PERSON = 'Please try again tomorrow. If you need a person, reply "human".'
USER_DAY_LIMIT = f"You have reached the limit of questions for today. {_ASK_A_PERSON}"
BOT_DAY_LIMIT = f"I have answered as many questions as I can today. {_ASK_A_PERSON}"
LIMIT_NOTICES: dict[LimitKind, str] = {
    "minute": TOO_FAST,
    "user_day": USER_DAY_LIMIT,
    "bot_day": BOT_DAY_LIMIT,
}


@dataclass(frozen=True)
class Answer:
    """How the LLM's answer was made, so that a wrong one can be explained."""

    verdict: Verdict
    passages: list[Passage]
    generations: list[Generation]  # One per attempt; the last one counts.
    chat_model: str


@dataclass(frozen=True)
class Failure:
    reason: str
    code: int | None = None


@dataclass(frozen=True)
class Reply:
    text: str  # Can be empty if `escalation` or `limited` is set.
    intent: str | None = None  # None if the message was not classified.
    answer: Answer | None = None  # Set if the LLM answered.
    failure: Failure | None = None  # Set if it should have, but could not.
    escalation: EscalationReason | None = None  # A person must answer.
    offer_human: bool = False
    limited: LimitKind | None = None  # Refused because of this limit.
    duration_ms: int = 0


class Responder(Protocol):
    async def reply(
        self, message_type: str, text: str | None, context: Context = Context()
    ) -> Reply | None:
        """None means: send nothing."""
        ...
