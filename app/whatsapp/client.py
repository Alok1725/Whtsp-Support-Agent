"""Sending messages: one interface, so the real sender can replace the mock."""

import logging
from collections import deque
from dataclasses import dataclass
from typing import Protocol
from uuid import uuid4

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Recipient:
    """At least one is set. A user with a username may have no phone number."""

    phone: str | None
    user_id: str | None


class WhatsAppClient(Protocol):
    async def send_text(self, recipient: Recipient, text: str, *, reply_to: str) -> str:
        """Send `text` as a reply to the message `reply_to`; return the new message's ID."""
        ...


@dataclass(frozen=True)
class SentMessage:
    recipient: Recipient
    text: str
    reply_to: str
    message_id: str


class MockWhatsAppClient:
    """Sends nothing. Remembers the last messages so they can be inspected."""

    def __init__(self) -> None:
        self.sent: deque[SentMessage] = deque(maxlen=100)

    async def send_text(self, recipient: Recipient, text: str, *, reply_to: str) -> str:
        message_id = f"mock.{uuid4().hex}"
        self.sent.append(SentMessage(recipient, text, reply_to, message_id))
        logger.info("mock_message_sent", extra={"text_length": len(text)})
        return message_id
