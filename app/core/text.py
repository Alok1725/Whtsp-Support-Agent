"""What text can hide, and how to find a contact in it."""

import re

# Can spell a whole message that no person sees: Unicode's tag characters copy ASCII, and
# the supplementary variation selectors can encode any bytes.
_HIDDEN_TEXT = re.compile("[\U000e0000-\U000e007f\U000e0100-\U000e01ef]")
# Zero-width characters and marks for the writing direction. The joiners U+200C and U+200D
# stay: Hindi, Persian and family emoji need them.
_INVISIBLE = re.compile("[\u00ad\u061c\u180e\u200b\u200e\u200f\u202a-\u202e\u2060-\u206f\ufeff]")

# The bare form needs a last part in one case: "PM.The" is a missing space, not a domain.
_LINK = re.compile(
    r"(?i:https?://|www\.)\S+|\S*@\S+|\b[\w-]+(?:\.[\w-]+)*\.(?:[a-z]{2,}|[A-Z]{2,})\b(?:/\S*)?"
)
_PHONE = re.compile(r"\d(?:[ -]?\d){7,}")


def has_hidden_text(text: str) -> bool:
    return _HIDDEN_TEXT.search(text) is not None


def remove_invisible(text: str) -> str:
    return _INVISIBLE.sub("", _HIDDEN_TEXT.sub("", text))


def contacts(text: str) -> set[str]:
    """Links, addresses, @names and long numbers: where a victim could be sent."""
    links = {match.casefold().strip(".,;:!?()<>\"'") for match in _LINK.findall(text)}
    return links | {re.sub(r"\D", "", match) for match in _PHONE.findall(text)}
