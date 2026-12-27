"""The Telegram client against a fake HTTP transport: nothing leaves the computer."""

import json

import httpx2
import pytest

from app.core.logging import configure_logging
from app.messaging import RETRY_DELAYS, Recipient, SendError
from app.telegram.client import POLL_SECONDS, TelegramClient
from tests.telegram_payloads import CHAT_ID, TOKEN

pytestmark = [pytest.mark.unit, pytest.mark.anyio]


def ok(result) -> httpx2.Response:
    return httpx2.Response(200, json={"ok": True, "result": result})


def refused(code: int, description: str = "Some reason", **parameters) -> httpx2.Response:
    body = {"ok": False, "error_code": code, "description": description}
    if parameters:
        body["parameters"] = parameters
    return httpx2.Response(code, json=body)


class FakeTelegram:
    def __init__(self, *outcomes) -> None:
        self.outcomes = list(outcomes)
        self.requests: list[httpx2.Request] = []
        self.waits: list[float] = []
        self.client = TelegramClient(TOKEN, transport=httpx2.MockTransport(self.handle), sleep=self.sleep)

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    async def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)

    async def send(self) -> str:
        return await self.client.send_text(Recipient(None, str(CHAT_ID)), "Hi", reply_to=f"{CHAT_ID}:7")


async def test_sending_matches_the_documentation() -> None:
    telegram = FakeTelegram(ok({"message_id": 8}))
    assert await telegram.send() == f"{CHAT_ID}:8"
    [request] = telegram.requests
    assert (request.method, str(request.url)) == (
        "POST", f"https://api.telegram.org/bot{TOKEN}/sendMessage")
    assert json.loads(request.content) == {
        "chat_id": CHAT_ID,
        "text": "Hi",
        "reply_parameters": {"message_id": 7, "allow_sending_without_reply": True},
    }


async def test_polling_asks_only_for_messages_and_waits_longer_than_telegram() -> None:
    telegram = FakeTelegram(ok([{"update_id": 1}]), ok([]))
    assert await telegram.client.get_updates(None) == [{"update_id": 1}]
    await telegram.client.get_updates(2)
    first, second = (json.loads(request.content) for request in telegram.requests)
    assert first == {"timeout": POLL_SECONDS, "allowed_updates": ["message"]}
    assert second["offset"] == 2
    # Otherwise our side would give up while Telegram is still waiting.
    assert telegram.requests[0].extensions["timeout"]["read"] > POLL_SECONDS


async def test_a_rate_limit_waits_as_long_as_telegram_says() -> None:
    telegram = FakeTelegram(refused(429, retry_after=9), ok({"message_id": 8}))
    await telegram.send()
    assert telegram.waits == [9]


async def test_a_very_long_wait_is_a_failure_instead() -> None:
    telegram = FakeTelegram(refused(429, retry_after=3600))
    with pytest.raises(SendError):
        await telegram.send()
    assert telegram.waits == []


async def test_no_connection_is_retried() -> None:
    telegram = FakeTelegram(httpx2.ConnectError("x"), ok({"message_id": 8}))
    await telegram.send()
    assert telegram.waits == [RETRY_DELAYS[0]]


@pytest.mark.parametrize("outcome", [refused(400), refused(403, "bot was blocked by the user"),
                                     httpx2.ReadTimeout("x"), httpx2.Response(502, text="<html>")])
async def test_permanent_and_unknown_outcomes_are_not_retried(outcome) -> None:
    telegram = FakeTelegram(outcome)
    with pytest.raises(SendError):
        await telegram.send()
    assert len(telegram.requests) == 1


@pytest.mark.parametrize("body", [[], {"ok": True}, {"ok": True, "result": {}}])
async def test_an_unexpected_success_is_an_error(body) -> None:
    telegram = FakeTelegram(httpx2.Response(200, json=body))
    with pytest.raises(SendError):
        await telegram.send()


@pytest.mark.security
@pytest.mark.parametrize("outcome", [ok({"message_id": 8}), refused(401, f"bad {TOKEN}"),
                                     httpx2.ConnectTimeout(f"https://api.telegram.org/bot{TOKEN}/x")])
@pytest.mark.parametrize("level", ["INFO", "DEBUG"])
async def test_the_token_in_the_url_is_never_logged(outcome, level, restore_logging) -> None:
    # The HTTP library logs every full URL at INFO, and this URL holds the token.
    import io

    stream = io.StringIO()
    configure_logging(level, stream=stream)
    error = ""
    try:
        await FakeTelegram(outcome, outcome, outcome).send()
    except SendError as caught:
        error = f"{caught!r} {caught.reason} {caught.__cause__!r}"
    assert TOKEN not in stream.getvalue() + error
