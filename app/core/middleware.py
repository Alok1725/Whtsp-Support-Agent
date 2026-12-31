"""One ASGI middleware for request IDs, the access log and unexpected errors.

Written against ASGI directly: an app is `async (scope, receive, send)`, so a
middleware is an app that calls another app and can wrap `send`.
"""

import logging
import time
import traceback
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.logging import request_id_var

logger = logging.getLogger(__name__)


class RequestContextMiddleware:
    """Wrap every HTTP request with an ID, a log line and a safe 500 response."""

    def __init__(self, app: ASGIApp, *, log_exception_messages: bool = False) -> None:
        self.app = app
        self.log_exception_messages = log_exception_messages

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":  # "lifespan" and "websocket" pass through.
            await self.app(scope, receive, send)
            return

        # Always generated here: a client-supplied ID could be faked or huge.
        request_id = uuid4().hex
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        status_code = 500
        response_started = False
        completed = False

        def log_completed() -> None:
            nonlocal completed
            if completed:
                return
            completed = True
            # Docker asks every 30 seconds. Only the answer "not ready" is news.
            passed_check = scope["path"] == "/ready" and status_code == 200
            logger.log(
                logging.DEBUG if passed_check else logging.INFO,
                "request_completed",
                extra={
                    "method": scope["method"],
                    "path": scope["path"],  # Never the query string.
                    "status_code": status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                },
            )

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status_code = message["status"]
                MutableHeaders(scope=message).append("X-Request-ID", request_id)
            await send(message)
            # Log as soon as the response is out: background tasks run after it,
            # inside the same call, and must not count as response time.
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                log_completed()

        try:
            await self.app(scope, receive, send_with_request_id)
        except Exception as error:
            self._log_unhandled(error)
            if response_started:  # Too late to replace the response.
                raise
            response = JSONResponse(
                {"detail": "Internal server error", "request_id": request_id},
                status_code=500,
            )
            await response(scope, receive, send_with_request_id)
        finally:
            log_completed()
            request_id_var.reset(token)

    def _log_unhandled(self, error: Exception) -> None:
        """Log where it failed. The message may hold user data, so it is opt-in."""
        details: dict[str, object] = {
            "error_type": type(error).__name__,
            "stack": [
                f"{frame.filename}:{frame.lineno} in {frame.name}"
                for frame in traceback.extract_tb(error.__traceback__)
            ],
        }
        if self.log_exception_messages:
            details["error_message"] = str(error)
        logger.error("unhandled_exception", extra=details)
