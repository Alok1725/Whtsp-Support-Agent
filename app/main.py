"""Application entry point.

Run with:  python -m uvicorn --factory app.main:create_app
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes import health
from app.core.config import Settings
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.database.engine import create_database_engine

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Code before `yield` runs once at startup, code after it at shutdown."""
    logger.info("application_started", extra={"app_env": app.state.settings.app_env})
    yield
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
        docs_url="/docs" if show_docs else None,
        redoc_url="/redoc" if show_docs else None,
        openapi_url="/openapi.json" if show_docs else None,
    )
    app.state.settings = settings
    # Creating an engine opens no connection, so the app starts even while the
    # database is down; /ready reports that.
    url = settings.database_url
    app.state.engine = create_database_engine(url) if url else None
    app.add_middleware(
        RequestContextMiddleware,
        log_exception_messages=settings.app_env == "development",
    )
    app.include_router(health.router)
    return app
