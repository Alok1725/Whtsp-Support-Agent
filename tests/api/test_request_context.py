"""Request IDs, the access log, and safe handling of unexpected errors."""

import json
import logging

import pytest
from fastapi import BackgroundTasks, FastAPI
from fastapi.testclient import TestClient

from app.api.routes.health import database_probe

pytestmark = pytest.mark.api

SECRET = "secret-token-123"


def add_failing_route(app: FastAPI) -> FastAPI:
    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError(f"database password is {SECRET}")

    return app


def test_each_request_gets_its_own_id(make_app) -> None:
    client = TestClient(make_app())
    first = client.get("/health").headers["X-Request-ID"]
    second = client.get("/health").headers["X-Request-ID"]
    assert len(first) == 32
    assert first != second


@pytest.mark.security
def test_a_client_supplied_request_id_is_not_trusted(make_app) -> None:
    response = TestClient(make_app()).get("/health", headers={"X-Request-ID": "chosen-by-client"})
    assert response.headers["X-Request-ID"] != "chosen-by-client"


def test_request_is_logged_with_status_and_duration(make_app, read_logs) -> None:
    response = TestClient(make_app()).get("/health")
    [entry] = read_logs("request_completed")
    assert entry["method"] == "GET"
    assert entry["path"] == "/health"
    assert entry["status_code"] == 200
    assert entry["duration_ms"] >= 0
    assert entry["request_id"] == response.headers["X-Request-ID"]


def test_a_passed_readiness_check_is_not_logged_but_a_failed_one_is(make_app, read_logs) -> None:
    # Docker asks every 30 seconds.
    app = make_app()
    client = TestClient(app)
    client.get("/ready")
    assert [entry["status_code"] for entry in read_logs("request_completed")] == [503]

    async def reachable() -> None: ...

    app.dependency_overrides[database_probe] = lambda: reachable
    assert client.get("/ready").status_code == 200
    assert len(read_logs("request_completed")) == 1


@pytest.mark.security
def test_query_string_is_never_logged(make_app, log_stream) -> None:
    TestClient(make_app()).get(f"/health?hub.verify_token={SECRET}")
    logged = "\n".join(
        line for line in log_stream.getvalue().splitlines() if '"logger": "app.' in line
    )
    assert "/health" in logged
    assert SECRET not in logged


def test_unknown_path_is_a_404_with_a_request_id(make_app, read_logs) -> None:
    response = TestClient(make_app()).get("/nope")
    assert response.status_code == 404
    assert "X-Request-ID" in response.headers
    assert read_logs("request_completed")[0]["status_code"] == 404


@pytest.mark.security
def test_unexpected_error_returns_a_generic_500(make_app, read_logs) -> None:
    response = TestClient(add_failing_route(make_app("production"))).get("/boom")
    request_id = response.headers["X-Request-ID"]
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error", "request_id": request_id}
    assert read_logs("request_completed")[0]["status_code"] == 500
    [error] = read_logs("unhandled_exception")
    assert error["error_type"] == "RuntimeError"
    assert error["request_id"] == request_id
    assert any("in boom" in frame for frame in error["stack"])


@pytest.mark.security
def test_exception_message_is_not_logged_in_production(make_app, log_stream) -> None:
    TestClient(add_failing_route(make_app("production"))).get("/boom")
    assert SECRET not in log_stream.getvalue()


def test_exception_message_is_logged_in_development(make_app, read_logs) -> None:
    TestClient(add_failing_route(make_app("development"))).get("/boom")
    assert SECRET in read_logs("unhandled_exception")[0]["error_message"]


def test_background_work_is_not_counted_as_response_time(make_app, log_stream) -> None:
    app = make_app()

    @app.get("/slow-after")
    async def slow_after(background: BackgroundTasks) -> None:
        background.add_task(lambda: logging.getLogger("app.test").info("background_ran"))

    TestClient(app).get("/slow-after")
    entries = [json.loads(line) for line in log_stream.getvalue().splitlines()]
    entries = [entry for entry in entries if entry["message"] in ("request_completed", "background_ran")]
    assert [entry["message"] for entry in entries] == ["request_completed", "background_ran"]
    # Background logs keep the request ID, so the work can be traced back.
    assert entries[0]["request_id"] == entries[1]["request_id"]
