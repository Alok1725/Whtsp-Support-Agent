"""Decide what to answer. A placeholder until the RAG pipeline is connected (1.4)."""

PLACEHOLDER = "Thanks, we received your question. Automatic answers are coming soon."
WELCOME = (
    "Hello! I am the college helpdesk bot. Please type your question, "
    "for example: When does the library open?"
)
TEXT_ONLY_NOTICE = "Sorry, I can only read text messages. Please type your question."

_MEDIA_TYPES = frozenset({"image", "audio", "video", "document", "sticker", "location", "contacts"})


def choose_reply(message_type: str, text: str | None) -> str | None:
    """Return the reply, or None for messages that need none (such as reactions)."""
    # Telegram sends "/start" when a user opens the bot.
    if message_type == "text" and text and text.split()[:1] == ["/start"]:
        return WELCOME
    if message_type == "text" and text and text.strip():
        return PLACEHOLDER
    if message_type in _MEDIA_TYPES:
        return TEXT_ONLY_NOTICE
    return None
