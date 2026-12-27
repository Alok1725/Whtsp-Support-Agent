"""Telegram updates shaped like the Bot API documentation (fake data)."""

from typing import Any

CHAT_ID = 5000000001  # Larger than 32 bits, as Telegram allows.
TOKEN = "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11"  # The example in the documentation.


def update(text: str | None = "Hello", /, *, update_id: int = 10, chat: dict | None = None,
           **changes: Any) -> dict[str, Any]:
    """One update holding a private message. Pass a field as None to leave it out."""
    message = {
        "message_id": 7,
        "from": {"id": CHAT_ID, "is_bot": False, "first_name": "Test"},
        "chat": {"id": CHAT_ID, "type": "private", "first_name": "Test", **(chat or {})},
        "date": 1749416383,
        "text": text,
        **changes,
    }
    return {"update_id": update_id, "message": {k: v for k, v in message.items() if v is not None}}
