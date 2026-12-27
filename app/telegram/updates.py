"""Turn Telegram updates into messages for the inbox. Only private chats count."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError

from app.messaging import StorableText

# Telegram marks the kind of content by which field is present. The names on the
# right are the ones the rest of the app uses (WhatsApp's).
_CONTENT_TYPES = {
    "photo": "image",
    "voice": "audio",
    "audio": "audio",
    "video": "video",
    "video_note": "video",
    "animation": "video",
    "document": "document",
    "sticker": "sticker",
    "location": "location",
    "contact": "contacts",
}


class _Chat(BaseModel):
    id: int
    type: str


class _User(BaseModel):
    is_bot: bool


class _Message(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    message_id: int
    chat: _Chat
    sender: _User = Field(validation_alias="from")
    date: AwareDatetime
    text: StorableText | None = None


@dataclass(frozen=True)
class TelegramMessage:
    """Has the fields of `app.messaging.Incoming`."""

    message_id: str  # "<chat>:<message>", because Telegram's ID is unique only per chat.
    user_id: str  # The chat to answer in.
    type: str
    text: str | None
    sent_at: datetime
    phone: None = None


@dataclass(frozen=True)
class ParsedUpdates:
    messages: list[TelegramMessage] = field(default_factory=list)
    skipped_count: int = 0  # Updates we couldn't read.
    next_offset: int | None = None  # Asking with it confirms everything before it.


def parse_updates(updates: list[dict[str, Any]]) -> ParsedUpdates:
    messages: list[TelegramMessage] = []
    skipped = 0
    for update in updates:
        raw = update.get("message")
        try:
            message = _Message.model_validate(raw)
        except ValidationError:
            skipped += 1
            continue
        # Two bots answering each other would never stop.
        if message.chat.type != "private" or message.sender.is_bot:
            continue
        messages.append(
            TelegramMessage(
                message_id=f"{message.chat.id}:{message.message_id}",
                user_id=str(message.chat.id),
                type=_content_type(raw),
                text=message.text,
                sent_at=message.date,
            )
        )
    # Unreadable updates count too, or Telegram would repeat them.
    ids = [update["update_id"] for update in updates if isinstance(update.get("update_id"), int)]
    return ParsedUpdates(messages, skipped, max(ids) + 1 if ids else None)


def _content_type(message: dict[str, Any]) -> str:
    if "text" in message:
        return "text"
    return next((name for key, name in _CONTENT_TYPES.items() if key in message), "unknown")
