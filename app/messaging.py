"""What every chat channel shares: the message shape, the sender interface, retries.

`app/whatsapp` and `app/telegram` depend on this module, never on each other.
"""

import logging
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Literal, Protocol
from uuid import uuid4

from pydantic import BeforeValidator

from app.core.text import remove_invisible

logger = logging.getLogger(__name__)

Channel = Literal["whatsapp", "telegram"]

# Our choice. A service that says how long to wait is obeyed instead.
RETRY_DELAYS = (1.0, 4.0)
MAX_RETRY_WAIT = 30.0


def storable(value: Any) -> Any:
    """Remove what PostgreSQL text cannot hold (NUL, lone surrogates) or nobody can see."""
    if isinstance(value, str):
        value = value.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")
        return remove_invisible(value)
    return value


StorableText = Annotated[str, BeforeValidator(storable)]


class Incoming(Protocol):
    """A received message. Each channel has its own class with these fields."""

    message_id: str
    user_id: str | None
    phone: str | None
    type: str
    text: str | None
    sent_at: datetime


@dataclass(frozen=True)
class Recipient:
    """At least one is set. Telegram uses only `user_id`: the private chat's ID."""

    phone: str | None
    user_id: str | None


class SendError(Exception):
    """The request was refused, or we cannot know whether it was carried out.

    `reason` can contain personal data, so store it but don't log it.
    """

    def __init__(
        self,
        reason: str,
        *,
        code: int | None = None,
        temporary: bool = False,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(reason)
        self.reason = reason
        self.code = code  # The service's error code, if it gave one.
        self.temporary = temporary  # Nothing was sent, and trying again can help.
        self.retry_after = retry_after  # Seconds, if the service said so.


class MessageSender(Protocol):
    async def send_text(self, recipient: Recipient, text: str, *, reply_to: str) -> str:
        """Send `text` as a reply to the message `reply_to`; return the new message's ID.

        Raises SendError.
        """
        ...

    async def close(self) -> None: ...


async def retry_temporary(
    send_once: Callable[[], Awaitable[str]], sleep: Callable[[float], Awaitable[None]]
) -> str:
    """Try up to three times, but only while nothing can have been sent.

    Neither Meta nor Telegram documents an idempotency key, so repeating a
    request that did arrive would send a second message.
    """
    for delay in RETRY_DELAYS:
        try:
            return await send_once()
        except SendError as error:
            wait = max(delay, error.retry_after or 0)
            if not error.temporary or wait > MAX_RETRY_WAIT:
                raise
            logger.warning("send_retried", extra={"error_code": error.code, "delay_s": wait})
        await sleep(wait)
    return await send_once()


@dataclass(frozen=True)
class SentMessage:
    recipient: Recipient
    text: str
    reply_to: str
    message_id: str


class MockSender:
    """Sends nothing. Remembers the last messages so they can be inspected."""

    def __init__(self) -> None:
        self.sent: deque[SentMessage] = deque(maxlen=100)

    async def send_text(self, recipient: Recipient, text: str, *, reply_to: str) -> str:
        message_id = f"mock.{uuid4().hex}"
        self.sent.append(SentMessage(recipient, text, reply_to, message_id))
        logger.info("mock_message_sent", extra={"text_length": len(text)})
        return message_id

    async def close(self) -> None:
        pass
