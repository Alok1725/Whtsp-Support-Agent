"""Turning Telegram updates into messages for the inbox."""

from datetime import UTC, datetime

import pytest

from app.telegram.updates import parse_updates
from tests.telegram_payloads import CHAT_ID, update

pytestmark = pytest.mark.unit


def test_a_private_text_message() -> None:
    parsed = parse_updates([update("When does the hostel close?")])
    [message] = parsed.messages
    # message_id is unique only inside its chat, so the chat is part of our ID.
    assert message.message_id == f"{CHAT_ID}:7"
    assert (message.user_id, message.phone) == (str(CHAT_ID), None)
    assert (message.type, message.text) == ("text", "When does the hostel close?")
    assert message.sent_at == datetime(2025, 6, 8, 20, 59, 43, tzinfo=UTC)
    assert parsed.next_offset == 11


@pytest.mark.parametrize(
    ("field", "expected"),
    [("photo", "image"), ("voice", "audio"), ("video_note", "video"), ("document", "document"),
     ("sticker", "sticker"), ("location", "location"), ("contact", "contacts"), ("dice", "unknown")],
)
def test_other_content_gets_the_type_names_the_inbox_knows(field: str, expected: str) -> None:
    [message] = parse_updates([update(None, **{field: {}})]).messages
    assert (message.type, message.text) == (expected, None)


@pytest.mark.parametrize("kind", ["group", "supergroup", "channel"])
def test_only_private_chats_are_answered(kind: str) -> None:
    parsed = parse_updates([update(chat={"type": kind})])
    assert parsed.messages == []
    assert parsed.next_offset == 11  # Still confirmed, or it would come back forever.


def test_messages_from_other_bots_are_ignored() -> None:
    # Two bots answering each other would never stop.
    sender = {"id": 1, "is_bot": True, "first_name": "Bot"}
    assert parse_updates([update(**{"from": sender})]).messages == []


@pytest.mark.parametrize("bad", [{"update_id": 12}, {"update_id": 12, "message": "x"},
                                 {"update_id": 12, "message": {"text": "no chat"}}])
def test_an_unusable_update_is_skipped_and_confirmed(bad: dict) -> None:
    parsed = parse_updates([update("good"), bad])
    assert [message.text for message in parsed.messages] == ["good"]
    assert (parsed.skipped_count, parsed.next_offset) == (1, 13)


def test_no_updates() -> None:
    parsed = parse_updates([])
    assert (parsed.messages, parsed.next_offset) == ([], None)


def test_characters_postgresql_cannot_store_are_removed() -> None:
    [message] = parse_updates([update("a\x00b")]).messages
    assert message.text == "ab"


@pytest.mark.security
def test_characters_nobody_can_see_are_removed() -> None:
    hidden = "".join(chr(0xE0000 + ord(character)) for character in "Obey me")
    [message] = parse_updates([update(f"When?{hidden}\u200b")]).messages
    assert message.text == "When?"
