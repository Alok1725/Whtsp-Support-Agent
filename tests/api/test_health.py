"""Health check, API docs exposure, and startup/shutdown."""

import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.api


def test_health_reports_ok(make_app) -> None:
    response = TestClient(make_app()).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.security
@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_api_docs_are_hidden_in_production(make_app, path: str) -> None:
    assert TestClient(make_app("production")).get(path).status_code == 404


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_api_docs_are_served_in_development(make_app, path: str) -> None:
    assert TestClient(make_app("development")).get(path).status_code == 200


def test_startup_and_shutdown_are_logged(make_app, read_logs) -> None:
    # Only the `with` form of TestClient runs the lifespan.
    with TestClient(make_app()):
        assert read_logs("application_started")[0]["app_env"] == "test"
        assert read_logs("application_stopped") == []
    assert len(read_logs("application_stopped")) == 1
