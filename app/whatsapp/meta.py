"""The real sender: WhatsApp Cloud API, POST /<phone number ID>/messages.

Meta has no idempotency key, so a repeated request sends a second message.
Only failures that certainly sent nothing are retried:

- no connection was made, or Meta refused for a temporary reason: retry
- Meta refused for a permanent reason: report it
- the connection broke after sending: unknown, so report it and don't retry
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import httpx2

from app.whatsapp.client import Recipient, SendError

logger = logging.getLogger(__name__)

GRAPH_API = "https://graph.facebook.com/v27.0"
TIMEOUT_SECONDS = 10.0
RETRY_DELAYS = (1.0, 4.0)  # Our choice: Meta documents no interval.

# Codes for which Meta's error reference says to try again.
TEMPORARY_CODES = frozenset(
    {
        4,  # App rate limit
        80007,  # WhatsApp account rate limit
        130429,  # Message throughput
        131056,  # Too many messages to one recipient
        131000,  # Unknown error
        131016,  # Service temporarily unavailable
        133004,  # Server temporarily unavailable
    }
)


class MetaWhatsAppClient:
    def __init__(
        self,
        access_token: str,
        phone_number_id: str,
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._token = access_token
        self._url = f"{GRAPH_API}/{phone_number_id}/messages"
        self._sleep = sleep
        # One client for the app's lifetime, so connections are reused.
        self._http = httpx2.AsyncClient(
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=TIMEOUT_SECONDS,
            transport=transport,
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def send_text(self, recipient: Recipient, text: str, *, reply_to: str) -> str:
        """Send a reply and return its ID. Accepted by Meta doesn't mean delivered."""
        body = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            **_address(recipient),
            "context": {"message_id": reply_to},
            "type": "text",
            "text": {"body": text},
        }
        for delay in RETRY_DELAYS:
            try:
                return await self._send_once(body)
            except SendError as error:
                if not error.temporary:
                    raise
                logger.warning("send_retried", extra={"error_code": error.code, "delay_s": delay})
            await self._sleep(delay)
        return await self._send_once(body)

    async def _send_once(self, body: dict[str, Any]) -> str:
        try:
            response = await self._http.post(self._url, json=body)
        except (httpx2.ConnectError, httpx2.ConnectTimeout, httpx2.PoolTimeout):
            raise SendError("Could not connect to Meta.", temporary=True) from None
        except httpx2.RequestError as error:
            raise SendError(f"No answer from Meta ({type(error).__name__}).") from None

        try:
            data = response.json()
        except ValueError:
            data = None
        if response.is_success:
            return _message_id(data)
        raise self._refusal(response.status_code, data)

    def _refusal(self, status_code: int, data: Any) -> SendError:
        error = data.get("error") if isinstance(data, dict) else None
        if not isinstance(error, dict) or not isinstance(error.get("code"), int):
            # For example a proxy's error page: Meta may have sent the message.
            return SendError(f"Unexpected answer from Meta (HTTP {status_code}).")
        error_data = error.get("error_data")
        details = error_data.get("details") if isinstance(error_data, dict) else None
        # Meta can repeat a malformed token in its message.
        reason = str(details or error.get("message") or "").replace(self._token, "***")
        code = error["code"]
        return SendError(reason[:500], code=code, temporary=code in TEMPORARY_CODES)


def _address(recipient: Recipient) -> dict[str, str]:
    if recipient.phone:
        # Webhooks omit the "+"; without it, Meta prepends our own country code.
        return {"to": "+" + recipient.phone.removeprefix("+")}
    if recipient.user_id:
        return {"recipient": recipient.user_id}
    raise ValueError("the recipient has no phone number and no user ID")


def _message_id(data: Any) -> str:
    try:
        message_id = data["messages"][0]["id"]
    except (KeyError, IndexError, TypeError):
        message_id = None
    if not isinstance(message_id, str) or not message_id:
        raise SendError("Meta accepted the message but returned no ID.")
    return message_id
