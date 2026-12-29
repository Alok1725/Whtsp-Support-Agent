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
     "Agent", "I need a human.", "My fee is wrong, let me talk to a person", "transfer me to an agent",
     # Added in 4.2b: calls and staff.
     "Can a staff member call me back?", "Please call me back", "Could someone from the office phone me?",
     "I want somebody to contact me", "Can I speak to a member of staff?", "let me talk to the staff",
     "I need a staff member", "Would somebody please ring me tomorrow?", "Please ask a person to call me",
     # A "no" that is about something else.
     "I don't want a bot, I want a human", "I don't understand this, connect me to an agent",
     "I'm not sure, can I talk to a person?", "Why can't I talk to a human?"],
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
        # Added in 4.2b: staff, calls and people that are only the topic.
        "Which staff member signs the no-dues form?",
        "When does the staff office open?",
        "Can a staff member lend me a laptop?",
        "Will the library call me when my book is back?",
        "Can I call the library?",
        "Who will contact me about my complaint?",
        "Can someone else collect my certificate?",
        "Can someone help me with form FE-1?",
        # ... and nobody who says no gets a case.
        "I don't want to talk to a human",
        "I do not need a human",
        "dont call me back",
        "You don't need to call me back, when does the gate close?",
        "No need to connect me to an agent",
        "good",
        "for you",  # Only filler words: no actual thanks.
        "???",
        "🙏",
        "नमस्ते, हॉस्टल कब बंद होता है?",
    ],
)
def test_everything_else_is_a_question(text: str) -> None:
    assert classify(text) == "question"
