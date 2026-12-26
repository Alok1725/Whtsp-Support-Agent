"""Application entry point.

Run with:  python -m uvicorn --factory app.main:create_app
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.routes import health, whatsapp
from app.core.config import Settings
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.database.engine import create_database_engine
from app.services.inbox import Inbox
from app.whatsapp.client import MockWhatsAppClient, WhatsAppClient
from app.whatsapp.meta import MetaWhatsAppClient

logger = logging.getLogger(__name__)

# Meta documents webhook payloads of up to 3 MB.
MAX_REQUEST_BYTES = 4 * 1024 * 1024


def create_whatsapp_client(settings: Settings) -> WhatsAppClient | None:
    """The configured sender, or None if there is none that production may use."""
    token, number_id = settings.whatsapp_access_token, settings.whatsapp_phone_number_id
    if settings.whatsapp_sender == "meta" and token and number_id:
        return MetaWhatsAppClient(token.get_secret_value(), number_id)
    # The mock would mark questions as answered that nobody answered.
    return None if settings.app_env == "production" else MockWhatsAppClient()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Code before `yield` runs once at startup, code after it at shutdown."""
    settings = app.state.settings
    logger.info(
        "application_started",
        extra={"app_env": settings.app_env, "whatsapp_sender": settings.whatsapp_sender},
    )
    if app.state.whatsapp is None:
        logger.error("whatsapp_sender_missing")  # The webhook answers 503.
    # In the background, so a long backlog doesn't delay startup.
    recovery = asyncio.create_task(app.state.inbox.recover()) if app.state.inbox else None
    yield
    if recovery is not None:
        recovery.cancel()
        with suppress(asyncio.CancelledError):
            await recovery
    if app.state.whatsapp is not None:
        await app.state.whatsapp.close()
    if app.state.engine is not None:
        await app.state.engine.dispose()  # Close the pooled connections.
    logger.info("application_stopped")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the application. Tests pass their own settings."""
    settings = settings or Settings()
    configure_logging(settings.log_level)

    # The interactive docs describe every endpoint, so hide them in production.
    show_docs = settings.app_env != "production"
    app = FastAPI(
        title=settings.app_name,
        lifespan=lifespan,
        max_body_size=MAX_REQUEST_BYTES,
        docs_url="/docs" if show_docs else None,
        redoc_url="/redoc" if show_docs else None,
        openapi_url="/openapi.json" if show_docs else None,
    )
    app.state.settings = settings
    # Creating an engine opens no connection, so the app starts even while the
    # database is down; /ready reports that.
    url = settings.database_url
    app.state.engine = create_database_engine(url) if url else None
    app.state.whatsapp = create_whatsapp_client(settings)
    app.state.inbox = None
    if app.state.engine is not None and app.state.whatsapp is not None:
        sessions = async_sessionmaker(app.state.engine, expire_on_commit=False)
        app.state.inbox = Inbox(sessions, app.state.whatsapp)
    app.add_middleware(
        RequestContextMiddleware,
        log_exception_messages=settings.app_env == "development",
    )
    app.include_router(health.router)
    app.include_router(whatsapp.router)
    return app
