"""Sorting messages by rules. Whatever is unclear must count as a question."""

import pytest

from app.workflow.intent import classify, confirms_deletion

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


# --- The user's own data (5.3) -------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    ["/delete", "delete", "Delete my data", "please delete all my data!", "Can you delete my chat history?",
     "I want to delete my messages", "erase everything", "Remove my personal information", "forget me",
     "clear this chat", "delete all of my conversations please", "delete everything about me",
     "How do I delete my data?", "How can I delete this chat?", "mera data delete karo", "mere saare messages delete kar do",
     "meri chat delete kardo please"],
)
def test_requests_to_delete_the_users_data(text: str) -> None:
    assert classify(text) == "delete_request"


@pytest.mark.parametrize(
    "text",
    ["/privacy", "Privacy policy", "What data do you store about me?", "What do you know about me?",
     "Do you save my messages?", "do you keep my data"],
)
def test_questions_about_privacy(text: str) -> None:
    assert classify(text) == "privacy"


@pytest.mark.parametrize(
    "text",
    ["How do I delete my hostel application?", "Can I remove a course from my registration?",
     "Delete my name from the hostel list", "Will the college delete my data after I leave?",
     "What information do I need for the hostel?", "Is there a course on data privacy?",
     "What data is needed for the fee refund?", "How do I clear my dues?", "clear my backlog",
     "I deleted the fee receipt, what now?", "Don't delete my data", "Remove my fine", "forget it",
     "When is the history exam?", "How do I correct my details?"],
)
def test_the_same_words_about_something_else_are_questions(text: str) -> None:
    assert classify(text) == "question"


@pytest.mark.parametrize("text", ["delete", "DELETE.", '"delete"', "yes", "Yes please", "yes, delete it", "confirm",
                                  "yes delete all my data", "Delete it now", "haan delete"])
def test_confirming_a_deletion(text: str) -> None:
    assert confirms_deletion(text)


@pytest.mark.parametrize("text", ["no", "ok", "don't delete", "no, don't delete it", "wait", "delete only the last one",
                                  "yes but keep my request", "What happens if I delete?", "",
                                  # The first request again, sent twice in a hurry.
                                  "/delete", "delete my data", "Delete everything"])
def test_everything_else_does_not_confirm(text: str) -> None:
    assert not confirms_deletion(text)
