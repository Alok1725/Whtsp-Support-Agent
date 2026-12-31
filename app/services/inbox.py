"""The message inbox: save first, acknowledge, then process.

Status: received -> processing -> answered | ignored | failed

- `store` ignores a message ID it already has, so repeated deliveries are harmless.
- `_claim` lets exactly one worker process a message.
- `recover` picks up messages that a crash left unfinished.

A crash after sending but before recording it means a second reply later:
at-least-once. Exactly-once isn't possible with an external API, and a repeated
answer is better than none.

All chat channels share this inbox; each has its own sender. "answered" means the
channel accepted the reply. WhatsApp reports later whether it reached the user: see
`record_statuses`.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import replace
from datetime import timedelta
from typing import Any

from sqlalchemy import ColumnElement, and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import array, insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.models import AnswerRecord, InboundMessage, MessageDelivery
from app.messaging import Channel, Incoming, MessageSender, Recipient, SendError
from app.services import replies
from app.services.escalations import Escalations
from app.services.history import Context, Limit, recent_context
from app.services.limits import Limiter
from app.services.replies import Answer, Reply, Responder
from app.services.retention import clear, erase_user
from app.whatsapp.payload import StatusUpdate

logger = logging.getLogger(__name__)

# A message still "processing" after this long was abandoned by a crash.
CLAIM_TIMEOUT = timedelta(minutes=5)
RECOVERY_SECONDS = 60

# Later wins, whatever the order of arrival. "failed" is last: never lose a failure.
_DELIVERY_ORDER = ("sent", "delivered", "read", "failed")

_ABANDONED = and_(
    InboundMessage.status == "processing",
    InboundMessage.claimed_at < func.now() - CLAIM_TIMEOUT,
)
_CLAIMABLE = or_(InboundMessage.status == "received", _ABANDONED)


class Inbox:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        senders: Mapping[Channel, MessageSender],
        responder: Responder,
        escalations: Escalations,
        limiter: Limiter,
    ) -> None:
        self._sessions = sessions
        self._senders = senders
        self._responder = responder
        self._escalations = escalations
        self._limiter = limiter
        # Messages of a channel that is switched off wait until it is back.
        self._available = and_(InboundMessage.channel.in_(list(senders)), _CLAIMABLE)

    async def store(self, channel: Channel, messages: Sequence[Incoming]) -> list[int]:
        """Save new messages in one transaction; return their row IDs, not duplicates'."""
        if not messages:
            return []
        rows = [
            {
                "channel": channel,
                "external_message_id": message.message_id,
                "sender_user_id": message.user_id,
                "sender_phone": message.phone,
                "message_type": message.type,
                "body": message.text,
                "sent_at": message.sent_at,
            }
            for message in messages
        ]
        # The unique constraint decides, not a SELECT first: two simultaneous
        # deliveries could both see "not there yet".
        statement = (
            insert(InboundMessage)
            .values(rows)
            .on_conflict_do_nothing(
                index_elements=[InboundMessage.channel, InboundMessage.external_message_id]
            )
            .returning(InboundMessage.id)
        )
        async with self._sessions.begin() as session:
            return sorted(await session.scalars(statement))

    async def record_statuses(self, statuses: Sequence[StatusUpdate]) -> None:
        """Save the latest status of messages we sent. Safe to repeat, in any order."""
        # One statement can't update a row twice, so keep one status per message.
        latest: dict[str, StatusUpdate] = {}
        for status in sorted(statuses, key=lambda item: _DELIVERY_ORDER.index(item.status)):
            latest[status.message_id] = status
        if not latest:
            return
        # A fixed order, so that two simultaneous webhooks can't deadlock.
        rows = [
            {
                "whatsapp_message_id": message_id,
                "status": status.status,
                "status_at": status.status_at,
                "error_code": status.error_code,
                "error_detail": status.error_detail,
            }
            for message_id, status in sorted(latest.items())
        ]
        statement = insert(MessageDelivery).values(rows)
        new, order = statement.excluded, array(_DELIVERY_ORDER)
        statement = statement.on_conflict_do_update(
            index_elements=[MessageDelivery.whatsapp_message_id],
            set_={
                "status": new.status,
                "status_at": new.status_at,
                "error_code": new.error_code,
                "error_detail": new.error_detail,
            },
            where=func.array_position(order, new.status)
            > func.array_position(order, MessageDelivery.status),
        )
        async with self._sessions.begin() as session:
            await session.execute(statement)
        for status in latest.values():
            if status.status == "failed":
                logger.warning("reply_delivery_failed", extra={"error_code": status.error_code})

    async def process_all(self, message_ids: Sequence[int]) -> None:
        """Process messages one by one. Never raises: it runs after the response."""
        for message_id in message_ids:
            try:
                await self._process(message_id)
            except Exception as error:
                # For example the database went away. `recover` retries it later.
                logger.error(
                    "message_processing_failed",
                    extra={"inbound_id": message_id, "error_type": type(error).__name__},
                )

    async def recover_forever(
        self, *, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    ) -> None:
        """At startup, and then every minute. Runs until it is cancelled.

        A restart takes seconds, so the message that the last run was answering is still
        claimed at startup. Later rounds leave "received" ones to their channel.
        """
        await self.recover()
        while True:
            await sleep(RECOVERY_SECONDS)
            await self.recover(_ABANDONED)

    async def recover(self, which: ColumnElement[bool] = _CLAIMABLE) -> None:
        """Process what an earlier run left unfinished."""
        try:
            async with self._sessions() as session:
                ids = list(
                    await session.scalars(
                        select(InboundMessage.id).where(self._available, which).order_by(InboundMessage.id)
                    )
                )
        except Exception as error:
            logger.error("inbox_recovery_failed", extra={"error_type": type(error).__name__})
            return
        if ids:
            logger.info("inbox_recovery_started", extra={"count": len(ids)})
        await self.process_all(ids)

    async def _process(self, message_id: int) -> None:
        message = await self._claim(message_id)
        if message is None:  # Another worker has it, or it is finished.
            return
        # No transaction is open while answering and sending: that takes seconds
        # and would hold a database connection.
        result: dict[str, Any] = {"status": "ignored"}
        reply = None
        erased = False
        try:
            reply = await self._reply(message)
            if reply is not None:
                result |= {"intent": reply.intent, "limited": reply.limited}
                erased = reply.erase and await self._erase(message)
                if reply.erase:
                    note = replies.DELETED if erased else replies.NOT_DELETED
                else:
                    note = await self._note(message, reply)
                text = "\n\n".join(part for part in (reply.text, note) if part)
            if reply is not None and text:
                result |= {"status": "answered", "reply_text": text}
                if reply.failure:
                    result |= _failed(reply.failure.reason, reply.failure.code)
                result["reply_message_id"] = await self._senders[message.channel].send_text(
                    Recipient(phone=message.sender_phone, user_id=message.sender_user_id),
                    text,
                    reply_to=message.external_message_id,
                )
                result["human_offered"] = note == replies.OFFER_HUMAN  # Only if it was sent.
        except SendError as error:
            logger.error("reply_failed", extra={"inbound_id": message_id, "error_code": error.code})
            result |= _failed(error.reason, error.code)
        except Exception as error:
            logger.error(
                "reply_failed",
                extra={"inbound_id": message_id, "error_type": type(error).__name__},
            )
            result |= _failed(f"Unexpected error ({type(error).__name__}).")

        this = InboundMessage.id == message_id
        async with self._sessions.begin() as session:
            saved = await session.execute(
                update(InboundMessage)
                .where(this)
                .values(**result)
                .returning(InboundMessage.id, InboundMessage.erased_at)
            )
            row = saved.one_or_none()  # None: the user deleted their data meanwhile.
            if row and reply is not None and reply.answer is not None:
                session.add(_record(message_id, reply.answer, reply.duration_ms))
            if row and (erased or row.erased_at):
                await clear(session, this)  # Don't bring back what was deleted.
        # Our own ID: the channels' message IDs contain a phone number or chat ID.
        logger.info(
            "message_processed",
            extra={
                "inbound_id": message_id,
                "channel": message.channel,
                "status": result["status"],
            },
        )

    async def _reply(self, message: InboundMessage) -> Reply | None:
        limit = await self._limit(message)
        if limit and limit.kind == "minute":  # Not even a greeting.
            return Reply(replies.TOO_FAST if limit.notify else "", limited=limit.kind)
        context = replace(await self._context(message), limit=limit)
        return await self._responder.reply(message.message_type, message.body, context)

    async def _limit(self, message: InboundMessage) -> Limit | None:
        """If counting fails, the message is answered: a limit must not silence the bot."""
        try:
            limit = await self._limiter.check(message)
        except Exception as error:
            logger.error(
                "limit_check_failed",
                extra={"inbound_id": message.id, "error_type": type(error).__name__},
            )
            return None
        if limit:
            logger.warning(
                "message_limited",
                extra={"inbound_id": message.id, "limit": limit.kind, "notice": limit.notify},
            )
        return limit

    async def _context(self, message: InboundMessage) -> Context:
        """An answer without memory is better than none."""
        try:
            return await recent_context(self._sessions, message)
        except Exception as error:
            logger.error(
                "history_unavailable",
                extra={"inbound_id": message.id, "error_type": type(error).__name__},
            )
            return Context()

    async def _note(self, message: InboundMessage, reply: Reply) -> str | None:
        """What to add about a human. A case is saved first and mentioned afterwards."""
        try:
            if reply.escalation:
                is_new = await self._escalations.open(message, reply.escalation)
                return replies.PASSED_ON if is_new else replies.ALREADY_PASSED_ON
            if reply.offer_human and await self._escalations.offer_due(message):
                return replies.OFFER_HUMAN
        except Exception as error:
            logger.error(
                "escalation_failed",
                extra={"inbound_id": message.id, "error_type": type(error).__name__},
            )
            return replies.NOT_PASSED_ON if reply.escalation else None
        return None

    async def _erase(self, message: InboundMessage) -> bool:
        """Delete first, say so afterwards."""
        try:
            await erase_user(self._sessions, message)
        except Exception as error:
            logger.error(
                "erasing_failed",
                extra={"inbound_id": message.id, "error_type": type(error).__name__},
            )
            return False
        return True

    async def _claim(self, message_id: int) -> InboundMessage | None:
        """Atomically mark a message as ours, or return None if it isn't available."""
        statement = (
            update(InboundMessage)
            .where(InboundMessage.id == message_id, self._available)
            .values(status="processing", claimed_at=func.now())
            .returning(InboundMessage)
        )
        async with self._sessions.begin() as session:
            return await session.scalar(statement)


def _failed(reason: str, code: int | None = None) -> dict[str, Any]:
    return {"status": "failed", "failure_reason": reason, "failure_code": code}


def _record(message_id: int, answer: Answer, duration_ms: int) -> AnswerRecord:
    verdict, generations = answer.verdict, answer.generations
    return AnswerRecord(
        inbound_message_id=message_id,
        found=verdict.result in ("supported", "partial"),
        result=verdict.result,
        problem=verdict.problem,
        evidence=verdict.evidence,
        attempts=len(generations),
        raw_text=generations[-1].text,
        passages=[
            {
                "source": passage.source_key,
                "chunk": passage.chunk_index,
                "score": round(passage.score, 4),
            }
            for passage in answer.passages
        ],
        chat_model=answer.chat_model,
        input_tokens=sum(item.input_tokens for item in generations),
        output_tokens=sum(item.output_tokens for item in generations),
        thought_tokens=sum(item.thought_tokens for item in generations),
        duration_ms=duration_ms,
    )
