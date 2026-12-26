"""Turning Meta's nested JSON into simple message objects."""

from datetime import UTC, datetime

import pytest

from app.whatsapp.payload import parse_webhook
from tests.payloads import MESSAGE_ID, PHONE, USER_ID, text_message, to_bytes, webhook

pytestmark = pytest.mark.unit


def test_text_message_from_the_documentation() -> None:
    [message] = parse_webhook(to_bytes(webhook(text_message("Does it come in blue?")))).messages
    assert message.message_id == MESSAGE_ID
    assert (message.user_id, message.phone) == (USER_ID, PHONE)
    assert (message.type, message.text) == ("text", "Does it come in blue?")
    assert message.sent_at == datetime(2025, 6, 8, 20, 59, 43, tzinfo=UTC)


def test_user_with_a_username_has_no_phone_number() -> None:
    [message] = parse_webhook(to_bytes(webhook(text_message(**{"from": None})))).messages
    assert (message.user_id, message.phone) == (USER_ID, None)


def test_older_payload_without_a_user_id() -> None:
    [message] = parse_webhook(to_bytes(webhook(text_message(from_user_id=None)))).messages
    assert (message.user_id, message.phone) == (None, PHONE)


def test_image_message_has_no_text() -> None:
    image = text_message(type="image", text=None, image={"id": "123", "mime_type": "image/jpeg"})
    [message] = parse_webhook(to_bytes(webhook(image))).messages
    assert (message.type, message.text) == ("image", None)


def test_several_messages_in_one_delivery() -> None:
    parsed = parse_webhook(to_bytes(webhook(text_message("a", id="1"), text_message("b", id="2"))))
    assert [message.text for message in parsed.messages] == ["a", "b"]


def test_status_updates_are_counted_not_treated_as_messages() -> None:
    parsed = parse_webhook(to_bytes(webhook(statuses=[{"id": "x", "status": "delivered"}])))
    assert (parsed.messages, parsed.status_count) == ([], 1)


@pytest.mark.parametrize(
    "bad",
    [
        text_message(id=None),
        text_message(**{"from": None}, from_user_id=None),
        text_message(timestamp="not-a-time"),
        text_message(timestamp="9" * 400),
        text_message(id=["not", "a", "string"]),
    ],
)
def test_one_malformed_message_does_not_lose_the_others(bad: dict) -> None:
    parsed = parse_webhook(to_bytes(webhook(bad, text_message("good", id="ok"))))
    assert [message.text for message in parsed.messages] == ["good"]
    assert parsed.skipped_count == 1


@pytest.mark.security
def test_characters_the_database_cannot_store_are_removed() -> None:
    # PostgreSQL rejects NUL and lone surrogates. Storing would fail on every
    # retry, so Meta would resend the same message for days.
    [message] = parse_webhook(to_bytes(webhook(text_message("a\x00b\ud800c")))).messages
    assert message.text == "ab?c"


@pytest.mark.parametrize("body", [b"", b"not json", b"\xff\xfe", b"[]", b"null", b'{"object": "page"}'])
def test_a_body_that_is_not_a_whatsapp_webhook_is_an_error(body: bytes) -> None:
    with pytest.raises(ValueError):
        parse_webhook(body)


@pytest.mark.parametrize("entry", [None, "x", [None], [{"changes": 5}], [{"changes": [{"field": "messages"}]}]])
def test_unexpected_nesting_yields_no_messages(entry: object) -> None:
    body = to_bytes({"object": "whatsapp_business_account", "entry": entry})
    assert parse_webhook(body).messages == []
