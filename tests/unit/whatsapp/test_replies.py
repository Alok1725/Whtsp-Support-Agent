"""Which incoming messages get an answer (the placeholder until RAG is connected)."""

import pytest

from app.services.replies import PLACEHOLDER, TEXT_ONLY_NOTICE, WELCOME, choose_reply

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("message_type", "text", "expected"),
    [
        ("text", "When does the hostel close?", PLACEHOLDER),
        ("text", "   ", None),
        ("text", "/start", WELCOME),
        ("text", "/start from-a-link", WELCOME),
        ("text", "/started late?", PLACEHOLDER),
        ("text", None, None),
        ("image", None, TEXT_ONLY_NOTICE),
        ("audio", None, TEXT_ONLY_NOTICE),
        ("reaction", None, None),
        ("system", None, None),
        ("something_new", None, None),
    ],
)
def test_choose_reply(message_type: str, text: str | None, expected: str | None) -> None:
    assert choose_reply(message_type, text) == expected
