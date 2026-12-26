"""`GET /ready`: can the app reach its database? (No real database needed.)"""

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.api.routes import health

pytestmark = pytest.mark.api


def client_with_probe(app, probe) -> TestClient:
    app.dependency_overrides[health.database_probe] = lambda: probe
    return TestClient(app)


def test_ready_when_the_database_answers(make_app) -> None:
    async def works() -> None:
        return None

    response = client_with_probe(make_app(), works).get("/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "database": "ok"}


def test_not_ready_when_no_database_is_configured(make_app) -> None:
    response = TestClient(make_app()).get("/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "database": "not_configured"}


@pytest.mark.security
def test_a_database_failure_is_a_503_without_details(make_app, log_stream) -> None:
    async def fails() -> None:
        raise ConnectionRefusedError("password authentication failed for user secret-user")

    response = client_with_probe(make_app("production"), fails).get("/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "database": "unreachable"}
    assert "secret-user" not in log_stream.getvalue()
    assert "ConnectionRefusedError" in log_stream.getvalue()


def test_a_hanging_database_times_out(make_app, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(health, "READINESS_TIMEOUT_SECONDS", 0.05)

    async def hangs() -> None:
        await asyncio.sleep(5)

    response = client_with_probe(make_app(), hangs).get("/ready")
    assert response.status_code == 503


def test_health_stays_ok_without_a_database(make_app) -> None:
    assert TestClient(make_app()).get("/health").status_code == 200
