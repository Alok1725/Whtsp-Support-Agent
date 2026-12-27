"""The public webhook endpoint, with the inbox replaced by a fake."""

import base64

import pytest
from fastapi.testclient import TestClient

from app.api.routes import whatsapp
from app.whatsapp.signature import sign
from tests.payloads import (
    MESSAGE_ID,
    PHONE,
    USER_ID,
    failure,
    status_update,
    text_message,
    to_bytes,
    webhook,
)

pytestmark = [pytest.mark.api, pytest.mark.security]

URL = "/webhooks/whatsapp"
VERIFY_TOKEN = "verify-token-for-tests"
APP_SECRET = "app-secret-for-tests"


class FakeInbox:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.stored: list = []
        self.processed: list[int] = []
        self.statuses: list = []
        self.calls: list[str] = []

    async def record_statuses(self, statuses: list) -> None:
        self.calls.append("statuses")
        self.statuses += statuses

    async def store(self, channel: str, messages: list) -> list[int]:
        assert channel == "whatsapp"
        self.calls.append("messages")
        if self.error:
            raise self.error
        self.stored += messages
        return list(range(1, len(messages) + 1))

    async def process_all(self, ids: list[int]) -> None:
        self.processed += ids


@pytest.fixture
def inbox() -> FakeInbox:
    return FakeInbox()


@pytest.fixture
def client(make_app, inbox: FakeInbox) -> TestClient:
    app = make_app(whatsapp_verify_token=VERIFY_TOKEN, whatsapp_app_secret=APP_SECRET)
    app.dependency_overrides[whatsapp.get_inbox] = lambda: inbox
    return TestClient(app)


def post(client: TestClient, body: bytes, signature: str | None = None):
    signature = sign(body, APP_SECRET) if signature is None else signature
    return client.post(URL, content=body, headers={"X-Hub-Signature-256": signature})


# --- GET: verification ---------------------------------------------------------


def verify(client: TestClient, **changes: str):
    params = {"hub.mode": "subscribe", "hub.verify_token": VERIFY_TOKEN, "hub.challenge": "1158201444"}
    return client.get(URL, params={**params, **changes})


def test_correct_token_returns_the_challenge_as_plain_text(client) -> None:
    response = verify(client)
    assert (response.status_code, response.text) == (200, "1158201444")
    assert response.headers["content-type"].startswith("text/plain")


@pytest.mark.parametrize("changes", [{"hub.verify_token": "wrong"}, {"hub.mode": "unsubscribe"},
                                     {"hub.verify_token": "\u00e9"}])
def test_wrong_token_or_mode_is_forbidden(client, changes: dict) -> None:
    response = verify(client, **changes)
    assert response.status_code == 403
    assert "1158201444" not in response.text


def test_missing_parameters_are_forbidden(client) -> None:
    assert client.get(URL).status_code == 403


# --- POST: delivery ------------------------------------------------------------


def test_signed_message_is_stored_then_processed(client, inbox) -> None:
    assert post(client, to_bytes(webhook(text_message("Hi")))).status_code == 200
    assert [message.text for message in inbox.stored] == ["Hi"]
    assert inbox.processed == [1]


@pytest.mark.parametrize("signature", ["", "sha256=" + "0" * 64, "nonsense"])
def test_bad_signature_is_forbidden_and_nothing_is_stored(client, inbox, signature: str) -> None:
    assert post(client, to_bytes(webhook(text_message())), signature).status_code == 403
    assert inbox.stored == []


def test_missing_signature_is_forbidden(client, inbox) -> None:
    assert client.post(URL, content=to_bytes(webhook(text_message()))).status_code == 403
    assert inbox.stored == []


def test_if_storing_fails_meta_is_asked_to_retry(client, inbox, log_stream) -> None:
    inbox.error = ConnectionRefusedError("secret-host refused")
    response = post(client, to_bytes(webhook(text_message())))
    assert response.status_code == 503
    assert "secret-host" not in response.text + log_stream.getvalue()
    assert inbox.processed == []


def test_a_signed_body_we_cannot_read_is_acknowledged(client, inbox, read_logs) -> None:
    # Retrying would never help, and Meta would keep retrying for days.
    assert post(client, b"not json").status_code == 200
    assert inbox.stored == []
    assert len(read_logs("webhook_unreadable")) == 1


def test_status_updates_are_recorded_and_not_answered(client, inbox) -> None:
    body = to_bytes(webhook(statuses=[status_update("failed", errors=failure())]))
    assert post(client, body).status_code == 200
    assert [(status.status, status.error_code) for status in inbox.statuses] == [("failed", 131031)]
    assert inbox.stored == [] and inbox.processed == []


def test_statuses_are_saved_before_messages(client, inbox) -> None:
    # The other way round, a status failure after the messages were saved would
    # make Meta redeliver them as duplicates, which are never processed.
    post(client, to_bytes(webhook(text_message(), statuses=[status_update()])))
    assert inbox.calls == ["statuses", "messages"]


def test_oversized_body_is_refused(client, inbox) -> None:
    assert post(client, b"x" * (4 * 1024 * 1024 + 1)).status_code == 413
    assert inbox.stored == []


def test_logs_contain_no_personal_data(client, log_stream) -> None:
    post(client, to_bytes(webhook(text_message("my private question"))))
    logs = log_stream.getvalue()
    # A WhatsApp message ID is base64 that contains a phone number.
    assert b"16503879439" in base64.b64decode(MESSAGE_ID.removeprefix("wamid."))
    for private in ("my private question", PHONE, USER_ID, MESSAGE_ID, "Test User"):
        assert private not in logs


# --- Missing configuration -----------------------------------------------------


def test_without_secrets_the_webhook_is_closed(make_app, inbox) -> None:
    app = make_app()
    app.dependency_overrides[whatsapp.get_inbox] = lambda: inbox
    client = TestClient(app)
    body = to_bytes(webhook(text_message()))
    assert verify(client).status_code == 503
    assert post(client, body, sign(body, "")).status_code == 503
    assert inbox.stored == []


def test_without_a_database_the_webhook_is_closed(make_app) -> None:
    client = TestClient(make_app(whatsapp_app_secret=APP_SECRET))
    assert post(client, to_bytes(webhook(text_message()))).status_code == 503


def test_production_refuses_the_mock_sender(make_app) -> None:
    # The mock would mark questions as answered that nobody answered. A 503 makes
    # Meta keep the message and try again.
    app = make_app("production", whatsapp_app_secret=APP_SECRET)
    assert app.state.whatsapp is None
    assert post(TestClient(app), to_bytes(webhook(text_message()))).status_code == 503


def test_the_real_sender_is_used_when_configured(make_app) -> None:
    app = make_app("production", whatsapp_sender="meta", whatsapp_access_token="t",
                   whatsapp_phone_number_id="1")
    assert type(app.state.whatsapp).__name__ == "MetaWhatsAppClient"


def test_production_with_only_telegram_keeps_the_whatsapp_webhook_closed(make_app) -> None:
    app = make_app("production", whatsapp_app_secret=APP_SECRET, telegram_bot_token="123:abc")
    app.state.inbox = FakeInbox()  # Telegram needs the inbox, so it exists.
    assert post(TestClient(app), to_bytes(webhook(text_message()))).status_code == 503
