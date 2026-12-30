"""Limits, so that nobody can flood the bot or use up everyone's LLM quota.

Sliding window log: every message is saved anyway, so counting the saved ones is
exact, survives a restart and needs no other service.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.models import AnswerRecord, InboundMessage
from app.services.history import SENDER, Limit, sender_of

MINUTE = timedelta(minutes=1)
DAY = timedelta(hours=24)
NOTICE_INTERVAL = timedelta(hours=1)  # Between two notices about a daily limit.


@dataclass(frozen=True)
class Limits:
    messages_per_minute: int = 10  # Of one user, of any kind.
    questions_per_day: int = 50  # Of one user.
    calls_per_day: int = 450  # Chat calls of the whole bot. Gemini's free tier allows 500.


class Limiter:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], limits: Limits) -> None:
        self._sessions = sessions
        self._limits = limits

    async def check(self, message: InboundMessage) -> Limit | None:
        """The limit that this message exceeds, if any."""
        own = (
            InboundMessage.channel == message.channel,
            SENDER == sender_of(message),
            # Only earlier ones: of many at once, exactly the first ones are served.
            InboundMessage.id < message.id,
        )
        most = self._limits.messages_per_minute
        latest = (
            select(InboundMessage.sent_at)
            .where(*own)
            .order_by(InboundMessage.id.desc())
            .limit(most + 1)
        )
        asked = select(func.count()).where(
            *own,
            InboundMessage.intent == "question",
            InboundMessage.limited.is_(None),
            InboundMessage.received_at > message.received_at - DAY,
        )
        told = select(InboundMessage.id).where(
            *own,
            InboundMessage.limited.in_(["user_day", "bot_day"]),
            InboundMessage.status == "answered",
            InboundMessage.received_at > message.received_at - NOTICE_INTERVAL,
        )
        calls = select(func.coalesce(func.sum(AnswerRecord.attempts), 0)).where(
            AnswerRecord.created_at > func.now() - DAY
        )
        async with self._sessions() as session:
            # The channel's own time: messages that waited for the bot are no flood.
            times = [message.sent_at, *await session.scalars(latest)]
            if _too_many(times, most):
                # Told once. Whoever keeps sending gets silence until a pause.
                return Limit("minute", notify=not _too_many(times[1:], most))
            row = await session.execute(
                select(asked.scalar_subquery(), calls.scalar_subquery(), told.exists())
            )
            questions, spent, already_told = row.one()
        if questions >= self._limits.questions_per_day:
            return Limit("user_day", notify=not already_told)
        if spent >= self._limits.calls_per_day:
            return Limit("bot_day", notify=not already_told)
        return None


def _too_many(newest_first: Sequence[datetime], most: int) -> bool:
    """Whether the newest message is more than the `most`-th within a minute."""
    return len(newest_first) > most and newest_first[most] > newest_first[0] - MINUTE
