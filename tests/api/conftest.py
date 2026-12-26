"""Fixtures for HTTP tests: a fresh app per test, with its logs captured."""

import io
import json

import pytest
from fastapi import FastAPI

from app.core.config import Settings
from app.core.logging import configure_logging
from app.main import create_app


@pytest.fixture
def log_stream(restore_logging) -> io.StringIO:
    return io.StringIO()


@pytest.fixture
def make_app(log_stream: io.StringIO):
    """Build an app for the given environment and send its logs to `log_stream`."""

    def build(app_env: str = "test", **settings: str) -> FastAPI:
        app = create_app(
            Settings(_env_file=None, app_env=app_env, log_level="INFO", postgres_password=None, **settings)
        )
        configure_logging("INFO", stream=log_stream)
        return app

    return build


@pytest.fixture
def read_logs(log_stream: io.StringIO):
    def read(message: str) -> list[dict]:
        entries = [json.loads(line) for line in log_stream.getvalue().splitlines()]
        return [entry for entry in entries if entry["message"] == message]

    return read
