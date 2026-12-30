"""Delete personal data: old messages, and at once what a user asks us to delete.

A user's request empties the messages of the last day instead of deleting them. The
limits count them, so otherwise "ask, delete, ask again" would get around every limit.
An emptied row says who wrote when, but nothing of what was said.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta

from sqlalchemy import ColumnElement, and_, delete, func, null, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.models import AnswerRecord, Escalation, InboundMessage, MessageDelivery
from app.services.history import SENDER, sender_of
from app.services.limits import DAY

logger = logging.getLogger(__name__)

KEEP = timedelta(days=30)
KEEP_ERASED = DAY  # As far back as the limits count.
HOUR = 3_600

_ERASED_IS_OVER = and_(
    InboundMessage.erased_at.is_not(None), InboundMessage.received_at < func.now() - KEEP_ERASED
)


async def erase_user(sessions: async_sessionmaker[AsyncSession], message: InboundMessage) -> None:
    """Delete what this user said before `message`, our answers and their cases.

    Safe to repeat. The caller empties `message` itself after replying: until then a
    crash must leave enough of it to try again.
    """
    sender = sender_of(message)
    earlier = and_(
        InboundMessage.channel == message.channel,
        SENDER == sender,
        InboundMessage.id < message.id,
    )
    cases = and_(Escalation.channel == message.channel, Escalation.sender == sender)
    async with sessions.begin() as session:
        await _delete_deliveries(session, select(Escalation.reply_message_id).where(cases))
        await session.execute(delete(Escalation).where(cases))
        count = await clear(session, earlier)
        # `earlier` only so that the index is used.
        await _delete_messages(session, and_(earlier, _ERASED_IS_OVER))
    logger.info("user_data_erased", extra={"messages": count})


async def clear(session: AsyncSession, which: ColumnElement[bool]) -> int:
    """Remove everything that was said from these messages and their answers."""
    # Messages first: this waits for a reply that is being saved right now, so that
    # the second statement sees its answer.
    cleared = await session.execute(
        update(InboundMessage)
        .where(which)
        .values(
            body=None,
            reply_text=None,
            failure_reason=None,
            human_offered=False,
            erased_at=func.now(),
        ),
        execution_options={"synchronize_session": False},
    )
    await session.execute(
        update(AnswerRecord)
        .where(AnswerRecord.inbound_message_id.in_(select(InboundMessage.id).where(which)))
        # `attempts` stays: the limit of the whole bot is the sum of it.
        .values(raw_text="", evidence=null(), passages=[], result=None, problem=None),
        execution_options={"synchronize_session": False},
    )
    return cleared.rowcount


async def delete_old_messages(sessions: async_sessionmaker[AsyncSession]) -> int:
    """Delete messages older than `KEEP`, and emptied ones older than `KEEP_ERASED`.

    The conversation of a user with an unfinished case stays: the staff need it.
    """
    limit = func.now() - KEEP
    unfinished = select(Escalation.id).where(
        Escalation.channel == InboundMessage.channel,
        Escalation.sender == SENDER,
        Escalation.status != "resolved",
    )
    async with sessions.begin() as session:
        count = await _delete_messages(
            session,
            or_(and_(InboundMessage.received_at < limit, ~unfinished.exists()), _ERASED_IS_OVER),
        )
        await session.execute(delete(MessageDelivery).where(MessageDelivery.status_at < limit))
    return count


async def _delete_messages(session: AsyncSession, which: ColumnElement[bool]) -> int:
    await _delete_deliveries(session, select(InboundMessage.reply_message_id).where(which))
    # Answers and cases go with their message (ON DELETE CASCADE).
    deleted = await session.execute(
        delete(InboundMessage).where(which), execution_options={"synchronize_session": False}
    )
    return deleted.rowcount


async def _delete_deliveries(session: AsyncSession, message_ids) -> None:
    """WhatsApp's message IDs contain the phone number."""
    await session.execute(
        delete(MessageDelivery).where(MessageDelivery.whatsapp_message_id.in_(message_ids)),
        execution_options={"synchronize_session": False},
    )


async def delete_forever(
    sessions: async_sessionmaker[AsyncSession],
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """At startup and then every hour. Runs until it is cancelled."""
    while True:
        try:
            count = await delete_old_messages(sessions)
            logger.info("old_messages_deleted", extra={"count": count})
        except Exception as error:
            logger.error("deleting_failed", extra={"error_type": type(error).__name__})
        await sleep(HOUR)
