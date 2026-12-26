"""Proof that a webhook was sent by Meta.

Meta computes HMAC-SHA256 over the request body with our App Secret as the key.
Only Meta and we know the secret, so only they can produce a matching value.
"""

import hashlib
import hmac

_PREFIX = "sha256="


def sign(body: bytes, secret: str) -> str:
    """The `X-Hub-Signature-256` value for a body."""
    return _PREFIX + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def is_valid_signature(body: bytes, header: str | None, secret: str) -> bool:
    """Check the header against the exact bytes received, never re-encoded JSON."""
    if not header:
        return False
    # compare_digest takes the same time wherever the values differ, so response
    # times reveal nothing. Bytes, because it refuses non-ASCII strings.
    return hmac.compare_digest(sign(body, secret).encode(), header.encode())
