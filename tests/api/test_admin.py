"""The staff's endpoints, with the escalation service replaced by a fake."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.api.routes import admin
from app.schemas.admin import Case, CaseDetails

pytestmark = [pytest.mark.api, pytest.mark.security]

KEY = "admin-key-for-tests"
CASES = "/admin/escalations"
CASE = {"id": 7, "channel": "telegram", "reason": "user_request", "status": "open",
        "created_at": datetime(2026, 12, 27, tzinfo=UTC), "message": "human"}


class FakeEscalations:
    def __init__(self, outcome: str = "sent") -> None:
        self.outcome = outcome
        self.sent: list[tuple[int, str]] = []

    async def list(self, *, resolved: bool = False) -> list[Case]:
        return [] if resolved else [Case(**CASE)]

    async def get(self, case_id: int) -> CaseDetails | None:
        return CaseDetails(**CASE, conversation=[]) if case_id == 7 else None

    async def reply(self, case_id: int, text: str) -> str:
        self.sent.append((case_id, text))
        return self.outcome

    async def close(self, case_id: int) -> str:
        return self.outcome


@pytest.fixture
def escalations() -> FakeEscalations:
    return FakeEscalations()


@pytest.fixture
def client(make_app, escalations) -> TestClient:
    app = make_app(admin_api_key=KEY)
    app.dependency_overrides[admin.get_escalations] = lambda: escalations
    return TestClient(app, headers={"X-Admin-Key": KEY})


ENDPOINTS = [("GET", CASES), ("GET", f"{CASES}/7"), ("POST", f"{CASES}/7/reply"), ("POST", f"{CASES}/7/close")]


@pytest.mark.parametrize(("method", "url"), ENDPOINTS)
@pytest.mark.parametrize("key", [None, "", "wrong", KEY + "x", KEY[:-1], KEY.upper()])
def test_every_endpoint_needs_the_key(client, escalations, read_logs, method, url, key) -> None:
    del client.headers["X-Admin-Key"]
    headers = {} if key is None else {"X-Admin-Key": key}
    response = client.request(method, url, headers=headers, json={"text": "Hello"} if "reply" in url else None)
    assert response.status_code == 401
    assert escalations.sent == []
    assert read_logs("admin_key_refused")


@pytest.mark.parametrize(("method", "url"), ENDPOINTS)
@pytest.mark.parametrize("settings", [{}, {"admin_api_key": "  "}])
def test_without_a_configured_key_the_endpoints_do_not_exist(make_app, settings, method, url) -> None:
    client = TestClient(make_app(**settings))
    assert client.request(method, url, headers={"X-Admin-Key": ""}).status_code == 404
    assert CASES not in client.get("/openapi.json").json()["paths"]


def test_without_a_database_they_say_so(make_app) -> None:
    client = TestClient(make_app(admin_api_key=KEY), headers={"X-Admin-Key": KEY})
    assert client.get(CASES).status_code == 503


def test_cases_can_be_listed_and_read(client) -> None:
    assert [case["id"] for case in client.get(CASES).json()] == [7]
    assert client.get(CASES, params={"resolved": True}).json() == []
    assert client.get(f"{CASES}/7").json()["message"] == "human"
    assert client.get(f"{CASES}/8").status_code == 404


@pytest.mark.parametrize(
    ("outcome", "status"),
    [("sent", 200), ("not_found", 404), ("not_open", 409), ("channel_off", 503), ("refused", 502), ("unknown", 504)],
)
def test_the_outcome_of_a_reply_decides_the_status_code(client, escalations, outcome, status) -> None:
    escalations.outcome = outcome
    assert client.post(f"{CASES}/7/reply", json={"text": "  At 8 PM.  "}).status_code == status
    assert escalations.sent == [(7, "At 8 PM.")]


@pytest.mark.parametrize(("outcome", "status"), [("closed", 200), ("not_found", 404), ("not_open", 409)])
def test_the_outcome_of_closing_decides_the_status_code(client, escalations, outcome, status) -> None:
    escalations.outcome = outcome
    assert client.post(f"{CASES}/7/close").status_code == status


@pytest.mark.parametrize("body", [{}, {"text": ""}, {"text": "   "}, {"text": "\x00"}, {"text": "x" * 3001}])
def test_an_empty_or_too_long_reply_is_refused(client, escalations, body) -> None:
    assert client.post(f"{CASES}/7/reply", json=body).status_code == 422
    assert escalations.sent == []


def test_neither_key_nor_text_is_logged(client, log_stream) -> None:
    client.post(f"{CASES}/7/reply", json={"text": "private words"})
    client.get(CASES, headers={"X-Admin-Key": "wrong-key-value"})
    for secret in (KEY, "wrong-key-value", "private words"):
        assert secret not in log_stream.getvalue()
