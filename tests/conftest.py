"""Shared fixtures."""

import logging

import pytest


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def restore_logging():
    """Put the global logging configuration back after a test that changes it."""
    names = ("", "uvicorn", "uvicorn.error", "uvicorn.access", "httpx2", "httpcore2", "httpx", "httpcore")
    saved = {
        name: (list(logging.getLogger(name).handlers), logging.getLogger(name).level,
               logging.getLogger(name).propagate)
        for name in names
    }
    yield
    for name, (handlers, level, propagate) in saved.items():
        logger = logging.getLogger(name)
        logger.handlers[:] = handlers
        logger.setLevel(level)
        logger.propagate = propagate
