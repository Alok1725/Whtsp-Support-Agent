"""Receive Telegram messages by long polling, so no public URL is needed.

    getUpdates(offset) -> save -> move the offset -> answer -> repeat

Telegram forgets an update once we ask with a higher offset, so the offset moves
only after the messages are saved. Until then Telegram keeps them, for up to 24
hours. Run one poller per bot.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from app.messaging import SendError
from app.services.inbox import Inbox
from app.telegram.client import TelegramClient
from app.telegram.updates import parse_updates

logger = logging.getLogger(__name__)

MAX_BACKOFF = 60
_REJECTED = {401, 404}  # The token is wrong or was replaced; asking again can't help.


async def poll_forever(
    client: TelegramClient,
    inbox: Inbox,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Run until cancelled. Stops by itself only if Telegram rejects the token."""
    offset: int | None = None
    failures = 0
    logger.info("telegram_polling_started")
    while True:
        try:
            parsed = parse_updates(await client.get_updates(offset))
            new_ids = await inbox.store("telegram", parsed.messages)
        except Exception as error:
            code = error.code if isinstance(error, SendError) else None
            if code in _REJECTED:
                logger.error("telegram_token_rejected", extra={"error_code": code})
                return
            failures += 1
            delay = min(2**failures, MAX_BACKOFF)
            logger.warning(
                "telegram_poll_failed",
                extra={"error_type": type(error).__name__, "error_code": code, "delay_s": delay},
            )
            await sleep(delay)
            continue

        failures = 0
        if parsed.next_offset is not None:
            offset = parsed.next_offset
            logger.info(
                "telegram_updates_received",
                extra={
                    "messages": len(parsed.messages),
                    "duplicates": len(parsed.messages) - len(new_ids),
                    "skipped": parsed.skipped_count,
                },
            )
        await inbox.process_all(new_ids)
