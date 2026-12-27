"""Short-term memory: what one user said shortly before a message.

`recent_context` is the only place that loads earlier messages for the model, and
it always filters by channel and user.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.models import InboundMessage

CONVERSATION_GAP = timedelta(minutes=30)  # Older messages belong to another conversation.
MAX_TURNS = 3
_LOOK_BACK = 10  # Messages to look through: some are greetings or failed.

# Who wrote a message. A WhatsApp user can have a user ID, a phone number or both.
SENDER = func.coalesce(InboundMessage.sender_user_id, InboundMessage.sender_phone)


def sender_of(message: InboundMessage) -> str | None:
    """The same rule as `SENDER`."""
    user_id = message.sender_user_id
    return message.sender_phone if user_id is None else user_id


@dataclass(frozen=True)
class Turn:
    question: str
    reply: str


@dataclass(frozen=True)
class Context:
    turns: Sequence[Turn] = field(default_factory=tuple)  # Oldest first.
    human_offered: bool = False  # In the reply just before this message.


async def recent_context(
    sessions: async_sessionmaker[AsyncSession], message: InboundMessage
) -> Context:
    statement = (
        select(InboundMessage)
        .where(
            InboundMessage.channel == message.channel,
            SENDER == sender_of(message),
            InboundMessage.id < message.id,
            InboundMessage.received_at > message.received_at - CONVERSATION_GAP,
        )
        .order_by(InboundMessage.id.desc())
        .limit(_LOOK_BACK)
    )
    async with sessions() as session:
        earlier = (await session.scalars(statement)).all()
    turns = [
        # The first paragraph is the answer. Sources and notes follow it.
        Turn(row.body, row.reply_text.split("\n\n")[0])
        for row in earlier
        if row.intent == "question" and row.status == "answered" and row.body and row.reply_text
    ]
    return Context(
        turns=tuple(reversed(turns[:MAX_TURNS])),
        human_offered=bool(earlier) and earlier[0].human_offered,
    )
