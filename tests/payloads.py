"""Webhook payloads shaped like the examples in Meta's documentation (fake data)."""

import json
from typing import Any

PHONE = "16505551234"
USER_ID = "US.13491208655302741918"
MESSAGE_ID = "wamid.HBgLMTY1MDM4Nzk0MzkVAgASGBQzQTRBNjU5OUFFRTAzODEwMTQ0RgA="


def text_message(text: str = "Hello", /, **changes: Any) -> dict[str, Any]:
    """One message object. Pass a field as None to leave it out."""
    message = {
        "from": PHONE,
        "from_user_id": USER_ID,
        "id": MESSAGE_ID,
        "timestamp": "1749416383",
        "type": "text",
        "text": {"body": text},
        **changes,
    }
    return {key: value for key, value in message.items() if value is not None}


def status_update(status: str = "delivered", /, **changes: Any) -> dict[str, Any]:
    """One status object: what became of a message we sent."""
    return {"id": "wamid.reply", "status": status, "timestamp": "1750030073",
            "recipient_id": PHONE, **changes}


def failure(code: int = 131031) -> list[dict[str, Any]]:
    return [{"code": code, "title": "Business Account locked", "message": "Business Account locked",
             "error_data": {"details": "Business account has been locked."}}]


def webhook(*messages: Any, statuses: list | None = None) -> dict[str, Any]:
    value: dict[str, Any] = {
        "messaging_product": "whatsapp",
        "metadata": {"display_phone_number": "15550783881", "phone_number_id": "106540352242922"},
    }
    if messages:
        value["contacts"] = [{"profile": {"name": "Test User"}, "wa_id": PHONE, "user_id": USER_ID}]
        value["messages"] = list(messages)
    if statuses:
        value["statuses"] = statuses
    return {
        "object": "whatsapp_business_account",
        "entry": [{"id": "102290129340398", "changes": [{"value": value, "field": "messages"}]}],
    }


def to_bytes(payload: Any) -> bytes:
    return json.dumps(payload).encode()
