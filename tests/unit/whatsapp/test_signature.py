"""Checking that a webhook really comes from Meta (HMAC-SHA256)."""

import pytest

from app.whatsapp.signature import is_valid_signature, sign

pytestmark = [pytest.mark.unit, pytest.mark.security]

# RFC 4231, test case 2: a published HMAC-SHA256 result, independent of our code.
SECRET = "Jefe"
BODY = b"what do ya want for nothing?"
SIGNATURE = "sha256=5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843"


def test_matches_the_published_vector() -> None:
    assert sign(BODY, SECRET) == SIGNATURE
    assert is_valid_signature(BODY, SIGNATURE, SECRET)


@pytest.mark.parametrize(
    ("body", "header", "secret"),
    [
        (BODY + b" ", SIGNATURE, SECRET),  # one extra byte
        (BODY, SIGNATURE, "other-secret"),
        (BODY, None, SECRET),
        (BODY, "", SECRET),
        (BODY, "sha256=", SECRET),
        (BODY, SIGNATURE.removeprefix("sha256="), SECRET),
        (BODY, SIGNATURE.replace("sha256=", "sha1="), SECRET),
        (BODY, "sha256=\u00e9\u00e9", SECRET),  # non-ASCII must not crash
    ],
)
def test_anything_else_is_rejected(body: bytes, header: str | None, secret: str) -> None:
    assert not is_valid_signature(body, header, secret)
