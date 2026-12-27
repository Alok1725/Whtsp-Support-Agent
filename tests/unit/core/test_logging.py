"""Structured (JSON) logging."""

import io
import json
import logging

import pytest

from app.core.logging import JsonFormatter, configure_logging, request_id_var

pytestmark = pytest.mark.unit


def make_record(message: str, **extra: object) -> logging.LogRecord:
    record = logging.LogRecord("app.test", logging.INFO, __file__, 1, message, (), None)
    record.__dict__.update(extra)
    return record


def test_record_becomes_one_json_object() -> None:
    entry = json.loads(JsonFormatter().format(make_record("hello", status_code=200)))
    assert entry["message"] == "hello"
    assert entry["level"] == "INFO"
    assert entry["logger"] == "app.test"
    assert entry["status_code"] == 200
    assert entry["timestamp"].endswith("+00:00")
    assert "request_id" not in entry


def test_request_id_is_added_while_a_request_is_being_handled() -> None:
    token = request_id_var.set("abc123")
    try:
        entry = json.loads(JsonFormatter().format(make_record("inside")))
    finally:
        request_id_var.reset(token)
    assert entry["request_id"] == "abc123"


@pytest.mark.security
def test_newlines_cannot_forge_a_second_log_line() -> None:
    line = JsonFormatter().format(make_record('first\n{"level": "CRITICAL"}'))
    assert "\n" not in line


def test_configuring_twice_does_not_duplicate_output(restore_logging) -> None:
    stream = io.StringIO()
    configure_logging("INFO", stream=io.StringIO())
    configure_logging("INFO", stream=stream)
    logging.getLogger("app.test").info("once")
    assert len(stream.getvalue().splitlines()) == 1


@pytest.mark.security
def test_uvicorn_access_log_is_switched_off(restore_logging) -> None:
    # Uvicorn's access log prints the query string, where Meta puts the webhook
    # verify token. Uvicorn skips it when the logger has no handlers.
    logging.getLogger("uvicorn.access").addHandler(logging.StreamHandler(io.StringIO()))
    configure_logging("INFO", stream=io.StringIO())
    assert not logging.getLogger("uvicorn.access").hasHandlers()


@pytest.mark.security
@pytest.mark.parametrize("name", ["httpx2", "httpcore2", "httpx", "httpcore"])
def test_http_clients_do_not_log_urls(name: str, restore_logging) -> None:
    configure_logging("DEBUG", stream=io.StringIO())
    assert not logging.getLogger(name).isEnabledFor(logging.INFO)
