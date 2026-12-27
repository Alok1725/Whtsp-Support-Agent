"""Cases that a person has to answer.

Status: open -> sending -> resolved

- `open` allows one unfinished case per user; a unique index decides.
- `reply` lets exactly one staff member answer a case.
- A case stays "sending" if nobody knows whether the reply arrived, for example
  after a crash. It is never sent again automatically. The staff can close it.
"""

import logging
from collections.abc import Mapping
from datetime import timedelta
from typing import Literal

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.models import Escalation, InboundMessage
from app.messaging import Channel, MessageSender, Recipient, SendError
from app.schemas.admin import Case, CaseDetails, ConversationMessage
from app.services.replies import FROM_STAFF, EscalationReason

logger = logging.getLogger(__name__)

# Offered after every unanswered question, a human would soon be asked for jokes.
OFFER_INTERVAL = timedelta(hours=24)
MESSAGES_BEFORE = 10  # Including the one that opened the case.
MESSAGES_AFTER = 20
MAX_LISTED = 100

ReplyOutcome = Literal["sent", "not_found", "not_open", "channel_off", "refused", "unknown"]
CloseOutcome = Literal["closed", "not_found", "not_open"]

# A WhatsApp user can have a user ID, a phone number or both.
_SENDER = func.coalesce(InboundMessage.sender_user_id, InboundMessage.sender_phone)


class Escalations:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        senders: Mapping[Channel, MessageSender],
    ) -> None:
        self._sessions = sessions
        self._senders = senders

    # --- Used by the inbox ---

    async def open(self, message: InboundMessage, reason: EscalationReason) -> bool:
        """Save a case. False if the user already has an unfinished one."""
        statement = (
            insert(Escalation)
            .values(
                inbound_message_id=message.id,
                channel=message.channel,
                sender=_sender(message),
                reason=reason,
            )
            .on_conflict_do_nothing()
            .returning(Escalation.id)
        )
        async with self._sessions.begin() as session:
            case_id = await session.scalar(statement)
        if case_id is not None:
            logger.info("escalation_opened", extra={"case_id": case_id, "reason": reason})
        return case_id is not None

    async def offer_due(self, message: InboundMessage) -> bool:
        """Whether to offer a human: no unfinished case and no recent offer."""
        sender = _sender(message)
        unfinished = select(Escalation.id).where(
            Escalation.channel == message.channel,
            Escalation.sender == sender,
            Escalation.status != "resolved",
        )
        offered = select(InboundMessage.id).where(
            InboundMessage.channel == message.channel,
            _SENDER == sender,
            InboundMessage.human_offered,
            InboundMessage.received_at > func.now() - OFFER_INTERVAL,
        )
        async with self._sessions() as session:
            return not await session.scalar(select(unfinished.exists() | offered.exists()))

    # --- Used by the staff ---

    async def list(self, *, resolved: bool = False) -> list[Case]:
        """Unfinished cases, oldest first; or the latest resolved ones."""
        status = Escalation.status
        statement = (
            select(Escalation, InboundMessage.body)
            .join(InboundMessage, InboundMessage.id == Escalation.inbound_message_id)
            .where(status == "resolved" if resolved else status != "resolved")
            .order_by(Escalation.id.desc() if resolved else Escalation.id)
            .limit(MAX_LISTED)
        )
        async with self._sessions() as session:
            return [Case(**_case(case, body)) for case, body in await session.execute(statement)]

    async def get(self, case_id: int) -> CaseDetails | None:
        async with self._sessions() as session:
            case = await session.get(Escalation, case_id)
            if case is None:
                return None
            own = select(InboundMessage).where(
                InboundMessage.channel == case.channel, _SENDER == case.sender
            )
            opened_by, newest_first = case.inbound_message_id, InboundMessage.id.desc()
            before = own.where(InboundMessage.id <= opened_by).limit(MESSAGES_BEFORE)
            after = own.where(InboundMessage.id > opened_by).limit(MESSAGES_AFTER)
            messages = [
                message
                for part in (before, after)
                for message in reversed((await session.scalars(part.order_by(newest_first))).all())
            ]
        body = next(message.body for message in messages if message.id == opened_by)
        return CaseDetails(
            **_case(case, body),
            resolved_at=case.resolved_at,
            staff_reply=case.reply_text,
            conversation=[
                ConversationMessage(
                    received_at=message.received_at, text=message.body, reply=message.reply_text
                )
                for message in messages
            ],
        )

    async def reply(self, case_id: int, text: str) -> ReplyOutcome:
        """Send the staff's answer to the user and resolve the case."""
        claim = (
            update(Escalation)
            .where(
                Escalation.id == case_id,
                Escalation.status == "open",
                Escalation.channel.in_(list(self._senders)),
            )
            .values(status="sending", reply_text=text)
            .returning(Escalation)
        )
        async with self._sessions.begin() as session:
            case = await session.scalar(claim)
            if case is None:
                existing = await session.get(Escalation, case_id)
                if existing is None:
                    return "not_found"
                return "channel_off" if existing.status == "open" else "not_open"
            message = await session.get_one(InboundMessage, case.inbound_message_id)

        # No transaction is open while sending, as in the inbox.
        try:
            reply_id = await self._senders[case.channel].send_text(
                Recipient(phone=message.sender_phone, user_id=message.sender_user_id),
                f"{FROM_STAFF}\n\n{text}",
                reply_to=message.external_message_id,
            )
        except Exception as error:
            code = error.code if isinstance(error, SendError) else None
            # With a code, or before a connection was made, nothing was delivered.
            refused = isinstance(error, SendError) and (error.temporary or code is not None)
            logger.error(
                "staff_reply_failed",
                extra={"case_id": case_id, "error_type": type(error).__name__, "error_code": code},
            )
            if not refused:
                return "unknown"
            async with self._sessions.begin() as session:
                await session.execute(
                    update(Escalation)
                    .where(Escalation.id == case_id, Escalation.status == "sending")
                    .values(status="open", reply_text=None)
                )
            return "refused"

        async with self._sessions.begin() as session:
            await session.execute(
                update(Escalation)
                .where(Escalation.id == case_id)
                .values(status="resolved", resolved_at=func.now(), reply_message_id=reply_id)
            )
        logger.info("escalation_resolved", extra={"case_id": case_id, "replied": True})
        return "sent"

    async def close(self, case_id: int) -> CloseOutcome:
        """Resolve a case without a message, for example spam."""
        statement = (
            update(Escalation)
            .where(Escalation.id == case_id, Escalation.status != "resolved")
            .values(status="resolved", resolved_at=func.now())
            .returning(Escalation.id)
        )
        async with self._sessions.begin() as session:
            if await session.scalar(statement) is None:
                exists = await session.get(Escalation, case_id)
                return "not_open" if exists else "not_found"
        logger.info("escalation_resolved", extra={"case_id": case_id, "replied": False})
        return "closed"


def _sender(message: InboundMessage) -> str | None:
    """The same rule as `_SENDER`."""
    user_id = message.sender_user_id
    return message.sender_phone if user_id is None else user_id


def _case(case: Escalation, body: str | None) -> dict[str, object]:
    return {
        "id": case.id,
        "channel": case.channel,
        "reason": case.reason,
        "status": case.status,
        "created_at": case.created_at,
        "message": body,
    }
