"""Structured logging: one JSON object per line, using only the standard library."""

import json
import logging
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import TextIO

# Set by the request middleware. A ContextVar is per asyncio task, so requests
# being handled at the same time each see their own value.
request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)

# Attributes every LogRecord has. Anything else was passed in with `extra=`.
_STANDARD_ATTRIBUTES = frozenset(logging.makeLogRecord({}).__dict__) | {
    "message",
    "asctime",
    "color_message",  # Added by Uvicorn: the message with terminal colour codes.
}


class JsonFormatter(logging.Formatter):
    """Turn a LogRecord into a single line of JSON."""

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if request_id := request_id_var.get():
            entry["request_id"] = request_id
        entry.update(
            (key, value)
            for key, value in record.__dict__.items()
            if key not in _STANDARD_ATTRIBUTES
        )
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        # json.dumps escapes newlines, so user input cannot forge extra lines.
        return json.dumps(entry, default=str)


class _AppHandler(logging.StreamHandler):
    """Marker type, so reconfiguring replaces our handler and leaves others."""


def configure_logging(level: str, stream: TextIO | None = None) -> None:
    """Send all logs to `stream` (default stderr) as JSON. Safe to call again."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        if isinstance(handler, _AppHandler):
            root.removeHandler(handler)

    handler = _AppHandler(stream)
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
    root.setLevel(level)

    # Route Uvicorn's own messages through our handler.
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True

    # HTTP clients log full URLs, and Telegram's contain the bot token. We use
    # httpx2; LangGraph brings httpx.
    for name in ("httpx2", "httpcore2", "httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)

    # Switch Uvicorn's access log off: it prints the query string, which can hold
    # secrets. RequestContextMiddleware logs the path only instead.
    access = logging.getLogger("uvicorn.access")
    access.handlers.clear()
    access.propagate = False
