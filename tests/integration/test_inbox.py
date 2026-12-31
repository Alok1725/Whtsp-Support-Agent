"""The inbox against a real PostgreSQL: duplicates, claiming, recovery, failures."""

import asyncio

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.database.models import AnswerRecord, InboundMessage, MessageDelivery
from app.main import create_app
from app.messaging import MockSender, SendError
from app.services.escalations import Escalations
from app.services.inbox import Inbox
from app.services.limits import Limiter, Limits
from app.llm.base import LLMError
from app.rag.documents import SourceDocument
from app.rag.ingestion import ingest
from app.services.replies import PASSED_ON, TEXT_ONLY_NOTICE, UNAVAILABLE, UNCONFIRMED
from app.telegram.updates import parse_updates
from app.whatsapp.payload import IncomingMessage, StatusUpdate
from app.whatsapp.signature import sign
from app.workflow.graph import Workflow
from tests.fakes import INVENTED, FakeLLM, FakeRetriever, draft
from tests.payloads import (
    MESSAGE_ID,
    PHONE,
    USER_ID,
    failure,
    status_update,
    text_message,
    to_bytes,
    webhook,
)
from tests.telegram_payloads import CHAT_ID
from tests.telegram_payloads import update as update_message

pytestmark = pytest.mark.integration


REPLY = "They close at 10 PM.\n\nSource: Hostel Rules"


def workflow(error: Exception | None = None, answers: tuple[str, ...] = ()) -> Workflow:
    return Workflow(FakeLLM(*answers), FakeRetriever(error))


def make_inbox(sessions, senders, responder) -> Inbox:
    return Inbox(sessions, senders, responder, Escalations(sessions, senders), Limiter(sessions, Limits()))


def incoming(content: str = "When?", **changes) -> IncomingMessage:
    return IncomingMessage.model_validate(text_message(content, **changes))


@pytest.fixture
def whatsapp() -> MockSender:
    return MockSender()


@pytest.fixture
def inbox(sessions, whatsapp) -> Inbox:
    return make_inbox(sessions, {"whatsapp": whatsapp}, workflow())


async def rows(sessions) -> list[InboundMessage]:
    async with sessions() as session:
        return list(await session.scalars(select(InboundMessage).order_by(InboundMessage.id)))


@pytest.mark.anyio
async def test_message_is_stored_and_answered(sessions, inbox, whatsapp) -> None:
    ids = await inbox.store("whatsapp", [incoming("When does the hostel close?")])
    assert [row.status for row in await rows(sessions)] == ["received"]
    await inbox.process_all(ids)
    [row] = await rows(sessions)
    [sent] = whatsapp.sent
    assert (row.status, row.reply_text, row.reply_message_id) == ("answered", REPLY, sent.message_id)
    assert (sent.recipient.phone, sent.recipient.user_id, sent.reply_to) == (PHONE, USER_ID, MESSAGE_ID)


@pytest.mark.anyio
async def test_a_redelivered_message_is_stored_once(sessions, inbox) -> None:
    assert len(await inbox.store("whatsapp", [incoming()])) == 1
    assert await inbox.store("whatsapp", [incoming()]) == []
    assert len(await inbox.store("whatsapp", [incoming(id="new"), incoming(id="new")])) == 1
    assert len(await rows(sessions)) == 2


@pytest.mark.anyio
async def test_simultaneous_duplicates_are_stored_once(sessions, inbox) -> None:
    results = await asyncio.gather(*(inbox.store("whatsapp", [incoming()]) for _ in range(5)))
    assert sum(len(ids) for ids in results) == 1
    assert len(await rows(sessions)) == 1


@pytest.mark.anyio
async def test_processing_twice_at_once_sends_one_reply(inbox, whatsapp) -> None:
    ids = await inbox.store("whatsapp", [incoming()])
    await asyncio.gather(*(inbox.process_all(ids) for _ in range(5)))
    assert len(whatsapp.sent) == 1


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("message_type", "status", "replies"),
    [("image", "answered", [TEXT_ONLY_NOTICE]), ("reaction", "ignored", [])],
)
async def test_messages_without_text(sessions, inbox, whatsapp, message_type, status, replies) -> None:
    await inbox.process_all(await inbox.store("whatsapp", [incoming(type=message_type, text=None)]))
    assert [row.status for row in await rows(sessions)] == [status]
    assert [sent.text for sent in whatsapp.sent] == replies


@pytest.mark.anyio
async def test_a_failed_send_is_recorded_and_does_not_stop_the_rest(sessions) -> None:
    class FailsOnce(MockSender):
        calls = 0

        async def send_text(self, *args, **kwargs) -> str:
            self.calls += 1
            if self.calls == 1:
                raise ConnectionError("network down")
            return await super().send_text(*args, **kwargs)

    inbox = make_inbox(sessions, {"whatsapp": FailsOnce()}, workflow())
    await inbox.process_all(await inbox.store("whatsapp", [incoming(id="1"), incoming(id="2")]))
    assert [row.status for row in await rows(sessions)] == ["failed", "answered"]


@pytest.mark.anyio
async def test_recovery_answers_messages_left_by_a_crash(sessions, inbox, whatsapp) -> None:
    await inbox.store("whatsapp", [incoming(id="never-started"), incoming(id="crashed-long-ago"),
                       incoming(id="in-progress-now"), incoming(id="done")])
    async with sessions.begin() as session:
        for message_id, status, age in [("crashed-long-ago", "processing", "10 minutes"),
                                        ("in-progress-now", "processing", "1 second"),
                                        ("done", "answered", "10 minutes")]:
            await session.execute(
                text("UPDATE inbound_messages SET status = :status, "
                     "claimed_at = now() - CAST(CAST(:age AS text) AS interval) "
                     "WHERE external_message_id = :id"),
                {"status": status, "age": age, "id": message_id},
            )
    await inbox.recover()
    assert [sent.reply_to for sent in whatsapp.sent] == ["never-started", "crashed-long-ago"]


@pytest.mark.anyio
async def test_a_message_abandoned_shortly_before_the_start_is_answered_later(sessions, inbox, whatsapp) -> None:
    # Docker restarts the bot within seconds, but a claim is respected for five minutes.
    await inbox.store("whatsapp", [incoming(id="cut-off")])
    claim = "UPDATE inbound_messages SET status = 'processing', claimed_at = now() - interval '{}'"
    async with sessions.begin() as session:
        await session.execute(text(claim.format("1 second")))
    await inbox.store("whatsapp", [incoming(id="waiting")])
    waits, sent = [], []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)
        sent.append(len(whatsapp.sent))
        if len(waits) == 1:
            await inbox.store("whatsapp", [incoming(id="new")])  # The channel answers this one.
            async with sessions.begin() as session:
                await session.execute(
                    text(claim.format("6 minutes") + " WHERE external_message_id = 'cut-off'"))
        if len(waits) == 3:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await inbox.recover_forever(sleep=sleep)
    assert waits == [60, 60, 60] and sent == [1, 2, 2]
    assert [message.reply_to for message in whatsapp.sent] == ["waiting", "cut-off"]


@pytest.mark.anyio
async def test_the_database_refuses_a_message_without_a_sender(sessions) -> None:
    async with sessions() as session:
        session.add(InboundMessage(channel="whatsapp", external_message_id="x", message_type="text",
                                   sent_at=incoming().sent_at))
        with pytest.raises(IntegrityError):
            await session.flush()


@pytest.mark.anyio
async def test_the_whole_path_over_http(sessions, owner_sessions, test_settings, restore_logging) -> None:
    settings = test_settings.model_copy(update={"whatsapp_app_secret": SecretStr("s")})
    await ingest(owner_sessions, FakeLLM(), [SourceDocument("hostel", "Hostel Rules", "Gates close at 10 PM.")])
    app = create_app(settings, llm=FakeLLM(draft("At 10 PM.")))
    body = to_bytes(webhook(text_message("When do the hostel gates close?")))

    def deliver_twice() -> list[int]:
        with TestClient(app) as client:
            headers = {"X-Hub-Signature-256": sign(body, "s")}
            return [client.post("/webhooks/whatsapp", content=body, headers=headers).status_code
                    for _ in range(2)]

    assert await asyncio.to_thread(deliver_twice) == [200, 200]
    assert [row.status for row in await rows(sessions)] == ["answered"]
    [sent] = app.state.whatsapp.sent
    assert sent.text == "At 10 PM.\n\nSource: Hostel Rules"
    assert app.state.llm.closed


@pytest.mark.anyio
async def test_metas_reason_for_a_refusal_is_recorded(sessions) -> None:
    class Refuses(MockSender):
        async def send_text(self, *args, **kwargs) -> str:
            raise SendError("Token expired.", code=190)

    inbox = make_inbox(sessions, {"whatsapp": Refuses()}, workflow())
    await inbox.process_all(await inbox.store("whatsapp", [incoming()]))
    [row] = await rows(sessions)
    assert (row.status, row.failure_code, row.failure_reason) == ("failed", 190, "Token expired.")


# --- Delivery statuses of our replies ------------------------------------------


def update(status: str, **changes) -> StatusUpdate:
    return StatusUpdate.model_validate(status_update(status, **changes))


async def deliveries(sessions) -> list[tuple]:
    async with sessions() as session:
        found = await session.scalars(select(MessageDelivery).order_by(MessageDelivery.whatsapp_message_id))
        return [(row.whatsapp_message_id, row.status, row.error_code) for row in found]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("arrivals", "final"),
    [
        (["sent", "delivered", "read"], "read"),
        (["read", "delivered", "sent"], "read"),  # Out of order.
        (["sent", "sent"], "sent"),  # Delivered twice.
        (["sent", "failed"], "failed"),
        (["failed", "sent"], "failed"),
    ],
)
async def test_a_delivery_status_only_moves_forward(sessions, inbox, arrivals, final) -> None:
    for status in arrivals:
        await inbox.record_statuses([update(status)])
    assert [row[1] for row in await deliveries(sessions)] == [final]


@pytest.mark.anyio
async def test_one_webhook_can_hold_several_statuses_of_one_message(sessions, inbox) -> None:
    await inbox.record_statuses([update("read"), update("sent"), update("sent", id="wamid.other")])
    assert await deliveries(sessions) == [("wamid.other", "sent", None), ("wamid.reply", "read", None)]


@pytest.mark.anyio
async def test_a_failed_delivery_keeps_metas_reason(sessions, inbox, caplog) -> None:
    await inbox.record_statuses([update("failed", errors=failure())])
    async with sessions() as session:
        [row] = await session.scalars(select(MessageDelivery))
    assert (row.error_code, row.error_detail) == (131031, "Business account has been locked.")
    [record] = [record for record in caplog.records if record.message == "reply_delivery_failed"]
    assert record.error_code == 131031


@pytest.mark.anyio
async def test_simultaneous_statuses_do_not_overwrite_a_later_one(sessions, inbox) -> None:
    await asyncio.gather(*(inbox.record_statuses([update(status)])
                           for status in ["sent", "read", "delivered", "sent", "delivered"]))
    assert [row[1] for row in await deliveries(sessions)] == ["read"]


# --- Two channels --------------------------------------------------------------


@pytest.mark.anyio
async def test_each_channel_is_answered_by_its_own_sender(sessions) -> None:
    whatsapp, telegram = MockSender(), MockSender()
    inbox = make_inbox(sessions, {"whatsapp": whatsapp, "telegram": telegram}, workflow())
    ids = await inbox.store("whatsapp", [incoming()])
    ids += await inbox.store("telegram", parse_updates([update_message("When?")]).messages)
    await inbox.process_all(ids)
    assert [sent.reply_to for sent in whatsapp.sent] == [MESSAGE_ID]
    assert [(sent.reply_to, sent.recipient.user_id) for sent in telegram.sent] == [
        (f"{CHAT_ID}:7", str(CHAT_ID))]
    assert [(row.channel, row.status) for row in await rows(sessions)] == [
        ("whatsapp", "answered"), ("telegram", "answered")]


@pytest.mark.anyio
async def test_the_same_id_on_two_channels_is_two_messages(sessions, inbox) -> None:
    assert len(await inbox.store("whatsapp", [incoming(id="1:1")])) == 1
    assert len(await inbox.store("telegram", [incoming(id="1:1")])) == 1
    assert await inbox.store("telegram", [incoming(id="1:1")]) == []


@pytest.mark.anyio
async def test_messages_of_a_switched_off_channel_wait(sessions, inbox, whatsapp) -> None:
    # For example TELEGRAM_BOT_TOKEN was removed: answer them when it is back.
    ids = await inbox.store("telegram", [incoming()])
    await inbox.process_all(ids)
    await inbox.recover()
    assert [row.status for row in await rows(sessions)] == ["received"]
    assert len(whatsapp.sent) == 0


# --- Answers -------------------------------------------------------------------


async def answers(sessions) -> list[AnswerRecord]:
    async with sessions() as session:
        return list(await session.scalars(select(AnswerRecord)))


@pytest.mark.anyio
async def test_how_an_answer_was_made_is_recorded(sessions, inbox) -> None:
    [inbound_id] = await inbox.store("whatsapp", [incoming()])
    await inbox.process_all([inbound_id])
    [record] = await answers(sessions)
    assert (record.inbound_message_id, record.found, record.raw_text) == (
        inbound_id, True, draft())
    assert (record.result, record.problem, record.attempts) == ("supported", None, 1)
    assert record.evidence == [{"source": "hostel_rules", "chunk": 2, "quote": "Gates close at 10 PM."}]
    assert record.passages == [{"source": "hostel_rules", "chunk": 2, "score": 0.81},
                               {"source": "fee_structure", "chunk": 0, "score": 0.6}]
    assert (record.chat_model, record.input_tokens, record.output_tokens, record.thought_tokens) == (
        "fake-chat", 100, 10, 5)
    assert record.duration_ms >= 0


@pytest.mark.anyio
async def test_a_rejected_answer_is_recorded_with_the_reason_and_the_whole_cost(sessions, whatsapp) -> None:
    inbox = make_inbox(sessions, {"whatsapp": whatsapp}, workflow(answers=(INVENTED,)))
    await inbox.process_all(await inbox.store("whatsapp", [incoming()]))
    assert [sent.text for sent in whatsapp.sent] == [f"{UNCONFIRMED}\n\n{PASSED_ON}"]
    [record] = await answers(sessions)
    assert (record.result, record.problem, record.attempts) == ("rejected", "quote_not_found", 2)
    assert (record.input_tokens, record.output_tokens, record.raw_text) == (200, 20, INVENTED)
    assert [row.status for row in await rows(sessions)] == ["answered"]


@pytest.mark.anyio
async def test_the_intent_is_stored_with_the_message(sessions, inbox) -> None:
    ids = await inbox.store("whatsapp", [incoming("When?", id="1"), incoming("Hello", id="2"),
                                         incoming("talk to a human", id="3"), incoming("/start", id="4")])
    await inbox.process_all(ids)
    assert [row.intent for row in await rows(sessions)] == ["question", "greeting", "human_request", None]


@pytest.mark.anyio
async def test_a_reply_without_the_llm_records_no_answer(sessions, inbox) -> None:
    await inbox.process_all(await inbox.store("whatsapp", [incoming("/start")]))
    assert await answers(sessions) == []


@pytest.mark.anyio
async def test_if_the_llm_fails_the_user_is_told_and_the_message_marked_failed(sessions, whatsapp) -> None:
    responder = workflow(LLMError("Gemini embedding failed (HTTP 429).", code=429))
    inbox = make_inbox(sessions, {"whatsapp": whatsapp}, responder)
    await inbox.process_all(await inbox.store("whatsapp", [incoming()]))
    assert [sent.text for sent in whatsapp.sent] == [UNAVAILABLE]
    [row] = await rows(sessions)
    assert (row.status, row.failure_code, row.reply_text) == ("failed", 429, UNAVAILABLE)
    assert row.intent == "question"
    assert row.reply_message_id is not None


@pytest.mark.anyio
async def test_an_answer_that_could_not_be_sent_is_kept(sessions) -> None:
    class Refuses(MockSender):
        async def send_text(self, *args, **kwargs) -> str:
            raise SendError("blocked", code=403)

    inbox = make_inbox(sessions, {"whatsapp": Refuses()}, workflow())
    await inbox.process_all(await inbox.store("whatsapp", [incoming()]))
    [row] = await rows(sessions)
    assert (row.status, row.failure_code, row.reply_text, row.reply_message_id) == ("failed", 403, REPLY, None)
    assert len(await answers(sessions)) == 1  # The quota was spent, so keep the evidence.
