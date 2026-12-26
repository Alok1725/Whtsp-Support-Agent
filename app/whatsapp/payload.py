"""Turn Meta's nested webhook JSON into a flat list of messages.

One delivery may hold many messages and status updates. Each message is
validated separately, so one malformed item doesn't lose the others.
"""

import json
from dataclasses import dataclass, field
from typing import Annotated, Any

from pydantic import (
    AliasPath,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)


def _storable(value: Any) -> Any:
    """Remove what PostgreSQL text cannot hold: NUL and lone surrogates."""
    if isinstance(value, str):
        return value.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")
    return value


StorableText = Annotated[str, BeforeValidator(_storable)]


class IncomingMessage(BaseModel):
    """A message from a user. Field names on the right are Meta's."""

    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    message_id: StorableText = Field(validation_alias="id", min_length=1, max_length=512)
    # Meta's business-scoped user ID. The phone number is missing for some users
    # who have a username; the user ID is missing in older payloads.
    user_id: StorableText | None = Field(default=None, validation_alias="from_user_id")
    phone: StorableText | None = Field(default=None, validation_alias="from")
    sent_at: AwareDatetime = Field(validation_alias="timestamp")
    type: StorableText
    text: StorableText | None = Field(default=None, validation_alias=AliasPath("text", "body"))

    @model_validator(mode="after")
    def _has_a_sender(self) -> "IncomingMessage":
        if not (self.user_id or self.phone):
            raise ValueError("the message has no sender")
        return self


@dataclass(frozen=True)
class ParsedWebhook:
    messages: list[IncomingMessage] = field(default_factory=list)
    status_count: int = 0  # Sent, delivered, read or failed updates.
    skipped_count: int = 0  # Messages that failed validation.


def _items(value: Any) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def parse_webhook(body: bytes) -> ParsedWebhook:
    """Parse a verified body. Raises ValueError if it isn't a WhatsApp webhook."""
    try:
        payload = json.loads(body)
    except RecursionError:
        raise ValueError("the JSON is nested too deeply") from None
    if not isinstance(payload, dict) or payload.get("object") != "whatsapp_business_account":
        raise ValueError("not a WhatsApp webhook")

    messages: list[IncomingMessage] = []
    status_count = skipped_count = 0
    for entry in _items(payload.get("entry")):
        for change in _items(entry.get("changes")):
            value = change.get("value")
            if change.get("field") != "messages" or not isinstance(value, dict):
                continue
            status_count += len(_items(value.get("statuses")))
            for item in _items(value.get("messages")):
                try:
                    messages.append(IncomingMessage.model_validate(item))
                except ValidationError:
                    skipped_count += 1
    return ParsedWebhook(messages, status_count, skipped_count)
