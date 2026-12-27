"""Passing conversations on to the staff, against a real PostgreSQL."""

import asyncio
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select, text

from app.database.models import Escalation, InboundMessage
from app.main import create_app
from app.messaging import MockSender, SendError
from app.services import replies
from app.services.escalations import Escalations
from app.services.inbox import Inbox
from app.telegram.updates import TelegramMessage
from app.workflow.graph import Workflow
from tests.fakes import INVENTED, NOTHING_FOUND, FakeLLM, FakeRetriever, draft

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

NOW = datetime(2026, 12, 27, tzinfo=UTC)
NOT_FOUND_WITH_OFFER = f"{replies.NOT_FOUND}\n\n{replies.OFFER_HUMAN}"


class Desk:
    """A bot with one channel, and what the staff can do."""

    def __init__(self, sessions, sender: MockSender | None = None, answers: tuple[str, ...] = (NOTHING_FOUND,)):
        self.sessions = sessions
        self.sender = sender or MockSender()
        self.escalations = Escalations(sessions, {"telegram": self.sender})
        self.inbox = Inbox(sessions, {"telegram": self.sender},
                           Workflow(FakeLLM(*answers), FakeRetriever()), self.escalations)
        self.count = 0

    async def receive(self, content: str, user: str = "1") -> int:
        self.count += 1
        message = TelegramMessage(f"{user}:{self.count}", user, "text", content, NOW)
        [message_id] = await self.inbox.store("telegram", [message])
        return message_id

    async def say(self, content: str, user: str = "1") -> str:
        """Send a message to the bot; return its reply."""
        await self.inbox.process_all([await self.receive(content, user)])
        return self.sender.sent[-1].text

    async def cases(self) -> list[Escalation]:
        async with self.sessions() as session:
            return list(await session.scalars(select(Escalation).order_by(Escalation.id)))

    async def run_sql(self, statement: str) -> None:
        async with self.sessions.begin() as session:
            await session.execute(text(statement))


@pytest.fixture
def desk(sessions) -> Desk:
    return Desk(sessions)


# --- Opening a case --------------------------------------------------------------


async def test_asking_for_a_human_opens_a_case_before_the_user_is_told(sessions) -> None:
    class Looks(MockSender):
        cases_when_sending = 0

        async def send_text(self, *args, **kwargs) -> str:
            self.cases_when_sending = len(await desk.cases())
            return await super().send_text(*args, **kwargs)

    desk = Desk(sessions, Looks())
    assert await desk.say("human") == replies.PASSED_ON
    assert desk.sender.cases_when_sending == 1
    [case] = await desk.cases()
    assert (case.channel, case.sender, case.reason, case.status) == ("telegram", "1", "user_request", "open")


async def test_asking_again_does_not_open_a_second_case(desk) -> None:
    await desk.say("human")
    assert await desk.say("human") == replies.ALREADY_PASSED_ON
    assert len(await desk.cases()) == 1
    assert await desk.say("human", user="2") == replies.PASSED_ON  # Another user is not affected.


async def test_simultaneous_requests_of_one_user_open_one_case(desk) -> None:
    ids = [await desk.receive("human") for _ in range(5)]
    await asyncio.gather(*(desk.inbox.process_all([message_id]) for message_id in ids))
    assert len(await desk.cases()) == 1
    assert sorted(sent.text for sent in desk.sender.sent).count(replies.PASSED_ON) == 1


async def test_after_a_case_is_resolved_a_new_one_can_be_opened(desk) -> None:
    await desk.say("human")
    await desk.escalations.close((await desk.cases())[0].id)
    assert await desk.say("human") == replies.PASSED_ON
    assert [case.status for case in await desk.cases()] == ["resolved", "open"]


async def test_an_answer_that_could_not_be_confirmed_is_passed_on(sessions) -> None:
    desk = Desk(sessions, answers=(INVENTED,))
    assert await desk.say("When?") == f"{replies.UNCONFIRMED}\n\n{replies.PASSED_ON}"
    assert [case.reason for case in await desk.cases()] == ["unconfirmed"]


async def test_the_bot_does_not_claim_a_case_that_was_not_saved(desk, monkeypatch, caplog) -> None:
    async def fails(*args):
        raise ConnectionError("secret-host")

    monkeypatch.setattr(desk.escalations, "open", fails)
    assert await desk.say("human") == replies.NOT_PASSED_ON
    assert await desk.cases() == []
    assert "escalation_failed" in caplog.text and "secret-host" not in caplog.text


async def test_a_message_processed_again_after_a_crash_opens_no_second_case(desk) -> None:
    message_id = await desk.receive("human")
    await desk.inbox.process_all([message_id])
    await desk.escalations.close((await desk.cases())[0].id)
    await desk.run_sql("UPDATE inbound_messages SET status = 'received'")
    await desk.inbox.recover()
    assert len(await desk.cases()) == 1


# --- Offering a human ------------------------------------------------------------


async def test_a_human_is_offered_only_once_a_day(desk) -> None:
    assert await desk.say("tell me a joke") == NOT_FOUND_WITH_OFFER
    assert await desk.say("another joke") == replies.NOT_FOUND
    assert await desk.say("tell me a joke", user="2") == NOT_FOUND_WITH_OFFER
    await desk.run_sql("UPDATE inbound_messages SET received_at = now() - interval '25 hours'")
    assert await desk.say("one more") == NOT_FOUND_WITH_OFFER
    assert await desk.cases() == []  # An offer is not a case.


async def test_an_incomplete_answer_offers_a_human_too(sessions) -> None:
    desk = Desk(sessions, answers=(draft(coverage="partial"),))
    assert (await desk.say("Everything?")).endswith(f"Source: Hostel Rules\n\n{replies.OFFER_HUMAN}")


async def test_no_offer_while_a_case_is_unfinished(desk) -> None:
    await desk.say("human")
    assert await desk.say("tell me a joke") == replies.NOT_FOUND


async def test_an_offer_that_was_not_sent_does_not_count(sessions) -> None:
    class FailsOnce(MockSender):
        failed = False

        async def send_text(self, *args, **kwargs) -> str:
            if not self.failed:
                self.failed = True
                raise SendError("network down")
            return await super().send_text(*args, **kwargs)

    desk = Desk(sessions, FailsOnce())
    await desk.inbox.process_all([await desk.receive("joke")])
    assert await desk.say("joke") == NOT_FOUND_WITH_OFFER


async def test_if_the_offer_cannot_be_checked_the_answer_is_still_sent(desk, monkeypatch) -> None:
    async def fails(*args):
        raise ConnectionError

    monkeypatch.setattr(desk.escalations, "offer_due", fails)
    assert await desk.say("joke") == replies.NOT_FOUND


# --- What the staff see ------------------------------------------------------------


async def test_the_list_shows_unfinished_cases_oldest_first(desk) -> None:
    for user in "123":
        await desk.say("human", user=user)
    first, second, third = await desk.cases()
    await desk.escalations.close(second.id)
    assert [case.id for case in await desk.escalations.list()] == [first.id, third.id]
    assert [case.id for case in await desk.escalations.list(resolved=True)] == [second.id]


async def test_a_case_shows_the_users_conversation_and_nobody_elses(desk) -> None:
    await desk.say("When does the library close?", user="777001")
    await desk.say("private question", user="2")
    await desk.say("human", user="777001")
    await desk.say("It is urgent", user="777001")
    [case] = await desk.escalations.list()
    details = await desk.escalations.get(case.id)
    assert [message.text for message in details.conversation] == [
        "When does the library close?", "human", "It is urgent"]
    assert details.conversation[0].reply == NOT_FOUND_WITH_OFFER
    assert "777001" not in details.model_dump_json()  # The staff don't need the user's ID.
    assert await desk.escalations.get(999_999) is None


async def test_a_long_conversation_is_shortened_around_the_request(desk) -> None:
    for number in range(12):
        await desk.receive(f"before {number}")
    await desk.say("human")
    for number in range(22):
        await desk.receive(f"after {number}")
    [case] = await desk.escalations.list()
    shown = [message.text for message in (await desk.escalations.get(case.id)).conversation]
    assert shown[:2] == ["before 3", "before 4"] and shown[9] == "human"
    assert shown[10] == "after 2" and shown[-1] == "after 21"


# --- What the staff do -------------------------------------------------------------


async def test_a_reply_reaches_the_user_and_resolves_the_case(desk) -> None:
    await desk.say("When does the library close?")
    await desk.say("human")
    [case] = await desk.cases()
    assert await desk.escalations.reply(case.id, "At 8 PM.") == "sent"
    sent = desk.sender.sent[-1]
    assert (sent.text, sent.recipient.user_id, sent.reply_to) == (f"{replies.FROM_STAFF}\n\nAt 8 PM.", "1", "1:2")
    [case] = await desk.cases()
    assert (case.status, case.reply_text, case.reply_message_id) == ("resolved", "At 8 PM.", sent.message_id)
    assert case.resolved_at is not None
    assert await desk.escalations.reply(case.id, "Again") == "not_open"
    assert await desk.escalations.reply(999_999, "Hello") == "not_found"
    assert (await desk.cases())[0].reply_text == "At 8 PM."


async def test_two_staff_members_replying_at_once_send_one_reply(desk) -> None:
    await desk.say("human")
    [case] = await desk.cases()
    outcomes = await asyncio.gather(*(desk.escalations.reply(case.id, f"Answer {n}") for n in range(5)))
    assert sorted(outcomes) == ["not_open"] * 4 + ["sent"]
    assert len(desk.sender.sent) == 2  # "Passed on", and one reply.


@pytest.mark.parametrize(
    ("error", "outcome", "status"),
    [
        (SendError("bot was blocked", code=403), "refused", "open"),
        (SendError("could not connect", temporary=True), "refused", "open"),
        (SendError("no answer"), "unknown", "sending"),  # It may have arrived: never send it twice.
        (RuntimeError("bug"), "unknown", "sending"),
    ],
)
async def test_a_reply_that_fails_does_not_resolve_the_case(sessions, error, outcome, status) -> None:
    class Fails(MockSender):
        broken = False

        async def send_text(self, *args, **kwargs) -> str:
            if self.broken:
                raise error
            return await super().send_text(*args, **kwargs)

    desk = Desk(sessions, Fails())
    await desk.say("human")
    desk.sender.broken = True
    [case] = await desk.cases()
    assert await desk.escalations.reply(case.id, "At 8 PM.") == outcome
    [case] = await desk.cases()
    assert (case.status, case.resolved_at) == (status, None)
    assert [listed.id for listed in await desk.escalations.list()] == [case.id]
    assert await desk.escalations.close(case.id) == "closed"  # Always possible.


async def test_a_case_of_a_switched_off_channel_stays_open(desk) -> None:
    await desk.say("human")
    [case] = await desk.cases()
    assert await Escalations(desk.sessions, {}).reply(case.id, "Hello") == "channel_off"
    assert [case.status for case in await desk.cases()] == ["open"]


async def test_closing_sends_nothing(desk) -> None:
    await desk.say("human")
    [case] = await desk.cases()
    assert await desk.escalations.close(case.id) == "closed"
    assert await desk.escalations.close(case.id) == "not_open"
    assert await desk.escalations.close(999_999) == "not_found"
    assert len(desk.sender.sent) == 1
    [case] = await desk.cases()
    assert (case.status, case.reply_text) == ("resolved", None)


async def test_the_whole_path_over_http(sessions, test_settings, restore_logging) -> None:
    desk = Desk(sessions)
    app = create_app(test_settings.model_copy(update={"admin_api_key": SecretStr("k" * 20)}), llm=FakeLLM())
    # Stored for WhatsApp, because the test settings have no Telegram token.
    await desk.receive("human")
    await desk.run_sql("UPDATE inbound_messages SET channel = 'whatsapp'")

    def work() -> tuple[int, dict, int]:
        with TestClient(app, headers={"X-Admin-Key": "k" * 20}) as client:
            for _ in range(50):  # The message is processed in the background at startup.
                if cases := client.get("/admin/escalations").json():
                    break
            url = f"/admin/escalations/{cases[0]['id']}"
            return (client.post(f"{url}/reply", json={"text": "At 8 PM."}).status_code,
                    client.get(url).json(), client.post(f"{url}/close").status_code)

    replied, details, closed = await asyncio.to_thread(work)
    assert (replied, details["status"], details["staff_reply"], closed) == (200, "resolved", "At 8 PM.", 409)
    assert app.state.whatsapp.sent[-1].text == f"{replies.FROM_STAFF}\n\nAt 8 PM."
    async with sessions() as session:
        assert await session.scalar(select(InboundMessage.reply_text)) == replies.PASSED_ON
