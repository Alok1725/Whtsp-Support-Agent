"""Application entry point.

Run with:  python -m uvicorn --factory app.main:create_app
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.routes import admin, health, whatsapp
from app.core.config import Settings
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.database.engine import create_database_engine
from app.llm.base import LanguageModel
from app.llm.gemini import Gemini
from app.messaging import Channel, MessageSender, MockSender
from app.rag.retriever import Retriever
from app.services.escalations import Escalations
from app.services.inbox import Inbox
from app.services.limits import Limiter, Limits
from app.services.retention import delete_forever
from app.telegram.client import TelegramClient
from app.telegram.poller import poll_forever
from app.whatsapp.meta import MetaWhatsAppClient
from app.workflow.graph import Workflow

logger = logging.getLogger(__name__)

# Meta documents webhook payloads of up to 3 MB.
MAX_REQUEST_BYTES = 4 * 1024 * 1024


def create_llm(settings: Settings) -> LanguageModel | None:
    """The language model, or None without a key."""
    if settings.gemini_api_key is None:
        return None
    return Gemini(
        settings.gemini_api_key.get_secret_value(),
        chat_model=settings.gemini_chat_model,
        embedding_model=settings.gemini_embedding_model,
    )


def create_whatsapp_client(settings: Settings) -> MessageSender | None:
    """The configured sender, or None if there is none that production may use."""
    token, number_id = settings.whatsapp_access_token, settings.whatsapp_phone_number_id
    if settings.whatsapp_sender == "meta" and token and number_id:
        return MetaWhatsAppClient(token.get_secret_value(), number_id)
    # The mock would mark questions as answered that nobody answered.
    return None if settings.app_env == "production" else MockSender()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Code before `yield` runs once at startup, code after it at shutdown."""
    settings = app.state.settings
    logger.info(
        "application_started",
        extra={
            "app_env": settings.app_env,
            "whatsapp_sender": settings.whatsapp_sender,
            "telegram": app.state.telegram is not None,
            "llm": app.state.llm is not None,
        },
    )
    if app.state.engine is None:
        logger.error("database_password_missing")  # POSTGRES_APP_PASSWORD
    if app.state.whatsapp is None:
        logger.error("whatsapp_sender_missing")  # The webhook answers 503.
    tasks: list[asyncio.Task[None]] = []
    if app.state.inbox is not None:
        # In the background, so a long backlog doesn't delay startup.
        tasks.append(asyncio.create_task(app.state.inbox.recover_forever()))
        tasks.append(asyncio.create_task(delete_forever(app.state.sessions)))
        if app.state.telegram is not None:
            tasks.append(asyncio.create_task(poll_forever(app.state.telegram, app.state.inbox)))
    yield
    for task in tasks:
        task.cancel()
    for task in tasks:
        with suppress(asyncio.CancelledError):
            await task
    for client in (app.state.whatsapp, app.state.telegram, app.state.llm):
        if client is not None:
            await client.close()
    if app.state.engine is not None:
        await app.state.engine.dispose()  # Close the pooled connections.
    logger.info("application_stopped")


def create_app(settings: Settings | None = None, *, llm: LanguageModel | None = None) -> FastAPI:
    """Build the application. Tests pass their own settings and a fake LLM."""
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
    url = settings.bot_database_url
    app.state.engine = create_database_engine(url) if url else None
    app.state.whatsapp = create_whatsapp_client(settings)
    token = settings.telegram_bot_token
    app.state.telegram = TelegramClient(token.get_secret_value()) if token else None
    senders: dict[Channel, MessageSender] = {}
    if app.state.whatsapp is not None:
        senders["whatsapp"] = app.state.whatsapp
    if app.state.telegram is not None:
        senders["telegram"] = app.state.telegram
    app.state.llm = llm or create_llm(settings)
    app.state.inbox = app.state.escalations = None
    if app.state.engine is not None and senders:
        sessions = async_sessionmaker(app.state.engine, expire_on_commit=False)
        app.state.sessions = sessions
        retriever = Retriever(sessions, app.state.llm) if app.state.llm else None
        app.state.escalations = Escalations(sessions, senders)
        workflow = Workflow(app.state.llm, retriever)
        limits = Limits(
            settings.user_messages_per_minute,
            settings.user_questions_per_day,
            settings.bot_calls_per_day,
        )
        app.state.inbox = Inbox(
            sessions, senders, workflow, app.state.escalations, Limiter(sessions, limits)
        )
    app.add_middleware(
        RequestContextMiddleware,
        log_exception_messages=settings.app_env == "development",
    )
    app.include_router(health.router)
    app.include_router(whatsapp.router)
    if settings.admin_api_key is not None:
        app.include_router(admin.router)
    return app
