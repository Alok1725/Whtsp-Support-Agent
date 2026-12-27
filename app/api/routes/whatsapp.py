"""The public WhatsApp webhook.

GET:  Meta checks once that we own this URL (webhook verification).
POST: Meta delivers messages and status updates (event delivery).
"""

import hmac
import logging
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import SecretStr

from app.core.config import Settings
from app.services.inbox import Inbox
from app.whatsapp.payload import parse_webhook
from app.whatsapp.signature import is_valid_signature

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks/whatsapp", tags=["whatsapp"])


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_inbox(request: Request) -> Inbox | None:
    # The inbox also serves Telegram, so it can exist without a WhatsApp sender.
    return request.app.state.inbox if request.app.state.whatsapp else None


def _require(secret: SecretStr | None) -> str:
    """Fail closed: without its secret the webhook accepts nothing."""
    if secret is None:
        raise HTTPException(503, "The WhatsApp webhook is not configured")
    return secret.get_secret_value()


@router.get("", response_class=PlainTextResponse)
async def verify_webhook(
    settings: Annotated[Settings, Depends(get_settings)],
    mode: Annotated[str, Query(alias="hub.mode")] = "",
    token: Annotated[str, Query(alias="hub.verify_token")] = "",
    challenge: Annotated[str, Query(alias="hub.challenge")] = "",
) -> str:
    expected = _require(settings.whatsapp_verify_token)
    if mode != "subscribe" or not hmac.compare_digest(token.encode(), expected.encode()):
        logger.warning("webhook_verification_refused")
        raise HTTPException(403, "Verification failed")
    logger.info("webhook_verified")
    return challenge


@router.post("")
async def receive_webhook(
    request: Request,
    background: BackgroundTasks,
    settings: Annotated[Settings, Depends(get_settings)],
    inbox: Annotated[Inbox | None, Depends(get_inbox)],
) -> dict[str, str]:
    secret = _require(settings.whatsapp_app_secret)
    if inbox is None:
        raise HTTPException(503, "The WhatsApp webhook is not configured")

    # 1. Authenticate the raw bytes before looking at their content.
    body = await request.body()
    if not is_valid_signature(body, request.headers.get("X-Hub-Signature-256"), secret):
        logger.warning("webhook_signature_refused")
        raise HTTPException(403, "Invalid signature")

    # 2. Parse. Genuine but unreadable: acknowledge, because retries can't help.
    try:
        webhook = parse_webhook(body)
    except ValueError:
        logger.error("webhook_unreadable", extra={"size": len(body)})
        return {"status": "ignored"}

    # 3. Save before acknowledging. Without a 200, Meta delivers it again.
    #    Messages last: if saving statuses failed after them, the redelivered
    #    messages would count as duplicates and never be processed.
    try:
        await inbox.record_statuses(webhook.statuses)
        new_ids = await inbox.store("whatsapp", webhook.messages)
    except Exception as error:
        logger.error("webhook_store_failed", extra={"error_type": type(error).__name__})
        raise HTTPException(503, "Temporarily unavailable") from None

    logger.info(
        "webhook_received",
        extra={
            "messages": len(webhook.messages),
            "duplicates": len(webhook.messages) - len(new_ids),
            "statuses": len(webhook.statuses),
            "skipped": webhook.skipped_count,
        },
    )
    # 4. Runs after the 200 has been sent.
    if new_ids:
        background.add_task(inbox.process_all, new_ids)
    return {"status": "received"}
