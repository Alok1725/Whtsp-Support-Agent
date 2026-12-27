"""Delete old messages: personal data is kept only as long as it is useful."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.models import Escalation, InboundMessage, MessageDelivery
from app.services.history import SENDER

logger = logging.getLogger(__name__)

KEEP = timedelta(days=30)
DAY = 86_400
HOUR = 3_600


async def delete_old_messages(sessions: async_sessionmaker[AsyncSession]) -> int:
    """Delete messages older than `KEEP`, with their answers and resolved cases.

    The conversation of a user with an unfinished case stays: the staff need it.
    """
    limit = func.now() - KEEP
    unfinished = select(Escalation.id).where(
        Escalation.channel == InboundMessage.channel,
        Escalation.sender == SENDER,
        Escalation.status != "resolved",
    )
    async with sessions.begin() as session:
        # Answers and cases go with their message (ON DELETE CASCADE).
        deleted = await session.execute(
            delete(InboundMessage).where(
                InboundMessage.received_at < limit, ~unfinished.exists()
            ),
            execution_options={"synchronize_session": False},
        )
        await session.execute(delete(MessageDelivery).where(MessageDelivery.status_at < limit))
    return deleted.rowcount


async def delete_forever(
    sessions: async_sessionmaker[AsyncSession],
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """At startup and then once a day. Runs until it is cancelled."""
    while True:
        wait = DAY
        try:
            count = await delete_old_messages(sessions)
            logger.info("old_messages_deleted", extra={"count": count})
        except Exception as error:
            logger.error("deleting_failed", extra={"error_type": type(error).__name__})
            wait = HOUR
        await sleep(wait)
