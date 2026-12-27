"""Sorting messages by rules. Whatever is unclear must count as a question."""

import pytest

from app.workflow.intent import classify

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("text", ["hi", "Hello!", "HEY there", "hiii", "Good morning sir", "Namaste 🙏", "hello, hello"])
def test_greetings(text: str) -> None:
    assert classify(text) == "greeting"


@pytest.mark.parametrize("text", ["thanks", "Thank you so much!", "ok thanks", "Thanks for your help 😊", "thx"])
def test_thanks(text: str) -> None:
    assert classify(text) == "thanks"


@pytest.mark.parametrize(
    "text",
    ["I want to talk to a human", "Can I speak with someone?", "connect me to a real person", "human please",
     "Agent", "I need a human.", "My fee is wrong, let me talk to a person", "transfer me to an agent"],
)
def test_requests_for_a_human(text: str) -> None:
    assert classify(text) == "human_request"


@pytest.mark.parametrize(
    "text",
    [
        "When do the hostel gates close?",
        "Hi, when do the hostel gates close?",  # A greeting with a question in it.
        "Thanks! And what about Sunday?",
        "Who do I contact about hostel leave?",
        "Do I need a person to sign the leave form?",
        "Who should I talk to about a mess rebate?",
        "Is there a human resources course?",
        "How do I contact the admin office?",
        "good",
        "for you",  # Only filler words: no actual thanks.
        "???",
        "🙏",
        "नमस्ते, हॉस्टल कब बंद होता है?",
    ],
)
def test_everything_else_is_a_question(text: str) -> None:
    assert classify(text) == "question"
