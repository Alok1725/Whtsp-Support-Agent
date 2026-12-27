"""What the staff's endpoints accept and return.

Users' phone numbers and chat IDs are left out: the staff don't need them to reply.
"""

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, Field

from app.messaging import Channel, storable
from app.services.replies import EscalationReason


class Case(BaseModel):
    id: int
    channel: Channel
    reason: EscalationReason
    status: Literal["open", "sending", "resolved"]
    created_at: datetime
    message: str | None  # The one that opened the case.


class ConversationMessage(BaseModel):
    received_at: datetime
    text: str | None  # Missing for a photo and the like.
    reply: str | None  # What the bot said.


class CaseDetails(Case):
    resolved_at: datetime | None = None
    staff_reply: str | None = None
    conversation: list[ConversationMessage]  # Oldest first.


def _clean(value: Any) -> Any:
    return storable(value).strip() if isinstance(value, str) else value


class StaffReply(BaseModel):
    # Telegram and WhatsApp allow 4,096 characters, including our heading.
    # Cleaned before the length is checked, so that spaces alone are refused.
    text: Annotated[str, BeforeValidator(_clean)] = Field(min_length=1, max_length=3000)


class Done(BaseModel):
    status: Literal["sent", "closed"]
