"""Telegram Bot API over HTTPS: https://api.telegram.org/bot<token>/<method>.

The token is part of the URL, so no URL may be logged or put in an error:
`configure_logging` silences the HTTP library, and errors here hold no URL.
"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import httpx2

from app.messaging import Recipient, SendError, retry_temporary

API = "https://api.telegram.org"
POLL_SECONDS = 30  # How long Telegram holds a request open while nothing is new.
TIMEOUT_SECONDS = 10.0


class TelegramClient:
    def __init__(
        self,
        token: str,
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._token = token
        self._sleep = sleep
        self._http = httpx2.AsyncClient(timeout=TIMEOUT_SECONDS, transport=transport)

    async def close(self) -> None:
        await self._http.aclose()

    async def get_updates(self, offset: int | None) -> list[dict[str, Any]]:
        """Wait for new updates (long polling). `offset` confirms all earlier ones."""
        body: dict[str, Any] = {"timeout": POLL_SECONDS, "allowed_updates": ["message"]}
        if offset is not None:
            body["offset"] = offset
        # Our side must wait longer than Telegram does.
        timeout = httpx2.Timeout(TIMEOUT_SECONDS, read=POLL_SECONDS + TIMEOUT_SECONDS)
        result = await self._call("getUpdates", body, timeout=timeout)
        if not isinstance(result, list):
            raise SendError("Unexpected answer from Telegram.")
        return [update for update in result if isinstance(update, dict)]

    async def send_text(self, recipient: Recipient, text: str, *, reply_to: str) -> str:
        if recipient.user_id is None:
            raise ValueError("the recipient has no chat ID")
        chat_id = int(recipient.user_id)
        body = {
            "chat_id": chat_id,
            "text": text,
            "reply_parameters": {
                "message_id": int(reply_to.rpartition(":")[2]),
                # Answer even if the user has deleted the question.
                "allow_sending_without_reply": True,
            },
        }

        async def send_once() -> str:
            result = await self._call("sendMessage", body)
            if not isinstance(result, dict) or not isinstance(result.get("message_id"), int):
                raise SendError("Telegram accepted the message but returned no ID.")
            return f"{chat_id}:{result['message_id']}"

        return await retry_temporary(send_once, self._sleep)

    async def _call(self, method: str, body: dict[str, Any], **options: Any) -> Any:
        """Call one method and return its `result`. Raises SendError."""
        try:
            response = await self._http.post(
                f"{API}/bot{self._token}/{method}", json=body, **options
            )
        except (httpx2.ConnectError, httpx2.ConnectTimeout, httpx2.PoolTimeout):
            raise SendError("Could not connect to Telegram.", temporary=True) from None
        except httpx2.RequestError as error:
            raise SendError(f"No answer from Telegram ({type(error).__name__}).") from None

        try:
            data = response.json()
        except ValueError:
            data = None
        if isinstance(data, dict) and data.get("ok") is True:
            return data.get("result")
        if not isinstance(data, dict) or not isinstance(data.get("error_code"), int):
            raise SendError(f"Unexpected answer from Telegram (HTTP {response.status_code}).")

        code = data["error_code"]
        parameters = data.get("parameters")
        retry_after = parameters.get("retry_after") if isinstance(parameters, dict) else None
        raise SendError(
            str(data.get("description") or "").replace(self._token, "***")[:500],
            code=code,
            temporary=code == 429,  # Too many requests: refused, so nothing was sent.
            retry_after=retry_after if isinstance(retry_after, int) else None,
        )
