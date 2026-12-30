"""Sort messages by rules: free, instant and predictable.

An LLM would understand more, but cost a second call per question. The rules are
narrow on purpose. What they miss counts as a question, which only costs a search.
"""

import re
from typing import Literal

Intent = Literal[
    "greeting",
    "thanks",
    "human_request",
    "privacy",
    "delete_request",
    "delete_confirmed",  # Only after our question; see `confirms_deletion`.
    "question",
]

_GREETING = re.compile(r"hi+|hello+|hey+|namaste|good (morning|afternoon|evening)")
_THANKS = re.compile(r"thanks|thank you|thankyou|thx|ty")
# Words that may surround a greeting or thanks without making it a question.
_FILLER = re.compile(
    r"\b(there|sir|madam|bot|everyone|ok|okay|great|so|very|much|a lot|again|for|your|the|help)\b"
)

_PERSON = (
    r"(an? |the )?(real |live |actual )?"
    r"(human|person|agent|someone|somebody|representative|operator|staff member|member of (the )?staff|staff)"
)
_CONTACT = r"(call|phone|ring|contact)"
_HUMAN_REQUEST = re.compile(
    rf"\b(talk|speak|chat|connect me|transfer me) (to|with) {_PERSON}\b"
    r"|\b(want|need) an? (human|agent|real person|staff member)$"
    r"|^(human|agent|real person)( please)?$"
    rf"|\b{_CONTACT} me back\b"
    # "Can someone from the office phone me?", but not "Will the library call me when ...?"
    rf"|\b(can|could|will|would|want|need|ask) {_PERSON}( from( \w+){{1,3}})?( to| please)* {_CONTACT} me\b"
)
# Removed before looking for a request: "I don't want to talk to a human".
_DECLINED = re.compile(
    rf"\b(don t|dont|do not|no need)( want| need| have)?( to)? "
    rf"((talk|speak|chat|connect me|transfer me) (to|with) {_PERSON}|{_PERSON}|{_CONTACT} me( back)?)\b"
)

_YES = re.compile(r"(yes|yeah|yep|yup|sure|haan)( (please|sure|do|sir|madam))*")

# The user's own data. Always the whole message: "delete my hostel application" is a
# question. A request only leads to our question, so it may be a little generous.
_DATA = r"(data|information|info|details|messages?|conversations?|chats?|chat history|history)"
_DELETE_REQUEST = re.compile(
    r"((please|can you|could you|i want to|i want you to|how (do|can) i) )*"
    r"(delete|((delete|erase|remove|clear) "
    rf"((all|of|my|this|our|stored|personal) )*({_DATA}|everything)|forget me)"
    r"( (about|of) me)?)( (please|now))*"
    # Hinglish: "mera data delete karo".
    rf"|(mera|mere|meri) ((sab|saara|saare|saari|sara|sare|sari) )?{_DATA} delete"
    r"( (kar|karo|kardo|do|dijiye|please))*"
)
_PRIVACY = re.compile(
    r"privacy( policy)?"
    rf"|what( {_DATA})? do you (store|keep|save|know|collect|have) (about|of) me"
    rf"|do you (store|keep|save) my {_DATA}"
)
_CONFIRM_DELETION = re.compile(
    rf"(({_YES.pattern}) )?(delete|confirm)( (it|all|everything|my data|please|now))*"
)


def accepts_offer(text: str) -> bool:
    """Whether the whole message is a yes. "ok" is not: it can mean "I see"."""
    return _YES.fullmatch(_words(text)) is not None


def confirms_deletion(text: str) -> bool:
    """Whether the whole message says yes to deleting everything."""
    # The request itself, sent twice in a hurry, confirms nothing.
    if text.strip().startswith("/") or _words(text) in ("delete my data", "delete everything"):
        return False
    return accepts_offer(text) or _CONFIRM_DELETION.fullmatch(_words(text)) is not None


def classify(text: str) -> Intent:
    words = _words(text)
    if _HUMAN_REQUEST.search(_DECLINED.sub(" ", words)):
        return "human_request"
    if _DELETE_REQUEST.fullmatch(words):
        return "delete_request"
    if _PRIVACY.fullmatch(words):
        return "privacy"
    core = " ".join(_FILLER.sub(" ", words).split())
    for pattern, intent in ((_GREETING, "greeting"), (_THANKS, "thanks")):
        # The whole message, so "Hi, when do the gates close?" stays a question.
        if re.fullmatch(rf"({pattern.pattern})( ({pattern.pattern}))*", core):
            return intent
    return "question"


def _words(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.lower()))
