"""Turn Meta's nested webhook JSON into flat lists of messages and statuses.

One delivery may hold many messages and status updates. Each item is
validated separately, so one malformed item doesn't lose the others.
"""

import json
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal, TypeVar

from pydantic import (
    AliasChoices,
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


def _error_code(value: Any) -> int | None:
    """An odd code must not hide the failure itself, so drop only the code."""
    return value if isinstance(value, int) and 0 <= value < 2**31 else None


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


class StatusUpdate(BaseModel):
    """What became of a message we sent."""

    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    message_id: StorableText = Field(validation_alias="id", min_length=1, max_length=512)
    # Meta also has "played", for voice messages, which we don't send.
    status: Literal["sent", "delivered", "read", "failed"]
    status_at: AwareDatetime = Field(validation_alias="timestamp")
    error_code: Annotated[int | None, BeforeValidator(_error_code)] = Field(
        default=None, validation_alias=AliasPath("errors", 0, "code")
    )
    error_detail: StorableText | None = Field(
        default=None,
        validation_alias=AliasChoices(
            AliasPath("errors", 0, "error_data", "details"), AliasPath("errors", 0, "title")
        ),
    )


@dataclass(frozen=True)
class ParsedWebhook:
    messages: list[IncomingMessage] = field(default_factory=list)
    statuses: list[StatusUpdate] = field(default_factory=list)
    skipped_count: int = 0  # Items that failed validation.


Item = TypeVar("Item", bound=BaseModel)


def _items(value: Any) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _valid(model: type[Item], items: list[dict[str, Any]]) -> list[Item]:
    valid = []
    for item in items:
        try:
            valid.append(model.model_validate(item))
        except ValidationError:
            continue
    return valid


def parse_webhook(body: bytes) -> ParsedWebhook:
    """Parse a verified body. Raises ValueError if it isn't a WhatsApp webhook."""
    try:
        payload = json.loads(body)
    except RecursionError:
        raise ValueError("the JSON is nested too deeply") from None
    if not isinstance(payload, dict) or payload.get("object") != "whatsapp_business_account":
        raise ValueError("not a WhatsApp webhook")

    messages: list[IncomingMessage] = []
    statuses: list[StatusUpdate] = []
    item_count = 0
    for entry in _items(payload.get("entry")):
        for change in _items(entry.get("changes")):
            value = change.get("value")
            if change.get("field") != "messages" or not isinstance(value, dict):
                continue
            message_items = _items(value.get("messages"))
            status_items = _items(value.get("statuses"))
            messages += _valid(IncomingMessage, message_items)
            statuses += _valid(StatusUpdate, status_items)
            item_count += len(message_items) + len(status_items)
    return ParsedWebhook(messages, statuses, item_count - len(messages) - len(statuses))
