"""The real sender, against a fake HTTP transport: nothing leaves the computer."""

import json

import httpx2
import pytest

from app.whatsapp.client import Recipient, SendError
from app.whatsapp.meta import RETRY_DELAYS, MetaWhatsAppClient
from tests.payloads import MESSAGE_ID, PHONE, USER_ID

pytestmark = [pytest.mark.unit, pytest.mark.anyio]

TOKEN = "token-for-tests"
ACCEPTED = httpx2.Response(200, json={"messaging_product": "whatsapp", "messages": [{"id": "wamid.reply"}]})


def refused(code: int, details: str = "Some details.", status: int = 400) -> httpx2.Response:
    error = {"message": f"(#{code}) Title", "type": "OAuthException", "code": code,
             "error_data": {"messaging_product": "whatsapp", "details": details}, "fbtrace_id": "x"}
    return httpx2.Response(status, json={"error": error})


class FakeMeta:
    """Gives the prepared outcomes in order and remembers requests and waits."""

    def __init__(self, *outcomes) -> None:
        self.outcomes = list(outcomes)
        self.requests: list[httpx2.Request] = []
        self.waits: list[float] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    async def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)

    async def send(self, recipient: Recipient = Recipient(PHONE, USER_ID)) -> str:
        client = MetaWhatsAppClient(
            access_token=TOKEN, phone_number_id="106540352242922",
            transport=httpx2.MockTransport(self.handle), sleep=self.sleep,
        )
        try:
            return await client.send_text(recipient, "Hello", reply_to=MESSAGE_ID)
        finally:
            await client.close()


async def test_the_request_matches_metas_documentation() -> None:
    meta = FakeMeta(ACCEPTED)
    assert await meta.send() == "wamid.reply"
    [request] = meta.requests
    assert request.method == "POST"
    assert str(request.url) == "https://graph.facebook.com/v27.0/106540352242922/messages"
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert json.loads(request.content) == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": f"+{PHONE}",  # Without "+", Meta prepends our own country code.
        "context": {"message_id": MESSAGE_ID},
        "type": "text",
        "text": {"body": "Hello"},
    }


async def test_a_phone_number_that_has_a_plus_keeps_one() -> None:
    meta = FakeMeta(ACCEPTED)
    await meta.send(Recipient(f"+{PHONE}", None))
    assert json.loads(meta.requests[0].content)["to"] == f"+{PHONE}"


async def test_a_user_without_a_phone_number_is_addressed_by_user_id() -> None:
    meta = FakeMeta(ACCEPTED)
    await meta.send(Recipient(None, USER_ID))
    body = json.loads(meta.requests[0].content)
    assert body["recipient"] == USER_ID and "to" not in body


@pytest.mark.parametrize("code", [4, 80007, 130429, 131000, 131016, 131056, 133004])
async def test_a_temporary_refusal_is_retried(code: int) -> None:
    meta = FakeMeta(refused(code), ACCEPTED)
    assert await meta.send() == "wamid.reply"
    assert meta.waits == [RETRY_DELAYS[0]]


async def test_retries_are_limited() -> None:
    meta = FakeMeta(*[refused(130429)] * 10)
    with pytest.raises(SendError) as error:
        await meta.send()
    assert error.value.code == 130429
    assert len(meta.requests) == len(RETRY_DELAYS) + 1


@pytest.mark.parametrize("code", [0, 190, 131030, 131031, 131047])
async def test_a_permanent_refusal_is_not_retried(code: int) -> None:
    meta = FakeMeta(refused(code, "Why it failed."))
    with pytest.raises(SendError) as error:
        await meta.send()
    assert (error.value.code, error.value.reason) == (code, "Why it failed.")
    assert len(meta.requests) == 1


async def test_a_failed_connection_is_retried_because_nothing_was_sent() -> None:
    meta = FakeMeta(httpx2.ConnectError("no route"), httpx2.ConnectTimeout("slow"), ACCEPTED)
    assert await meta.send() == "wamid.reply"


@pytest.mark.parametrize("outcome", [httpx2.ReadTimeout("slow"), httpx2.ReadError("reset"),
                                     httpx2.Response(502, text="<html>Bad gateway</html>")])
async def test_an_unknown_outcome_is_not_retried(outcome) -> None:
    # Meta may have sent the message, so a retry could send it twice.
    meta = FakeMeta(outcome)
    with pytest.raises(SendError) as error:
        await meta.send()
    assert error.value.code is None
    assert len(meta.requests) == 1


@pytest.mark.parametrize("body", [{}, [], {"messages": []}, {"messages": [{"id": None}]}])
async def test_a_success_without_a_message_id_is_an_error_and_not_retried(body) -> None:
    meta = FakeMeta(httpx2.Response(200, json=body))
    with pytest.raises(SendError):
        await meta.send()
    assert len(meta.requests) == 1


@pytest.mark.security
async def test_the_token_never_appears_in_an_error() -> None:
    meta = FakeMeta(httpx2.Response(401, json={"error": {"code": 190, "message": f"Malformed token {TOKEN}"}}))
    with pytest.raises(SendError) as error:
        await meta.send()
    assert error.value.code == 190
    assert TOKEN not in str(error.value) + error.value.reason


@pytest.mark.security
async def test_logs_hold_no_token_text_or_recipient(caplog) -> None:
    caplog.set_level("DEBUG")
    await FakeMeta(refused(130429, f"to {PHONE}"), ACCEPTED).send()
    logs = "\n".join(f"{record.getMessage()} {record.__dict__}" for record in caplog.records)
    assert "send_retried" in logs
    for private in (TOKEN, "Hello", PHONE, MESSAGE_ID):
        assert private not in logs
