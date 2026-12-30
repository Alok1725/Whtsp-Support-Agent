""""Delete my data": what goes, what stays for a day, and who is never touched."""

import asyncio

import pytest
from sqlalchemy import text

from app.messaging import MockSender, SendError
from app.services import inbox as inbox_module
from app.services import replies
from app.services.limits import Limits
from app.services.retention import delete_old_messages
from tests.fakes import INVENTED, FakeLLM, draft
from tests.integration.desk import Desk

pytestmark = [pytest.mark.integration, pytest.mark.anyio, pytest.mark.security]

AGE = "UPDATE inbound_messages SET received_at = received_at - interval '{}'"


@pytest.fixture
def desk(sessions) -> Desk:
    return Desk(sessions, answers=(draft(),))


async def everything(sessions, tables=("inbound_messages", "answers", "escalations", "message_deliveries")) -> str:
    """All rows as text, so that a forgotten column can't hide."""
    async with sessions() as session:
        return "\n".join([
            row for table in tables
            for row in await session.scalars(text(f"SELECT row_to_json(t)::text FROM {table} t"))
        ])


async def count(sessions, table: str) -> int:
    async with sessions() as session:
        return await session.scalar(text(f"SELECT count(*) FROM {table}"))


async def delete_my_data(desk: Desk, user: str = "1") -> str:
    assert await desk.say("delete my data", user) == replies.CONFIRM_DELETION
    return await desk.say("delete", user)


# --- What is deleted -----------------------------------------------------------------


async def test_nothing_that_was_said_is_left(sessions) -> None:
    desk = Desk(sessions, answers=(draft(), INVENTED))
    await desk.say("When do the zebra gates close?")
    await desk.say("Do the zebra gates open?")  # Rejected twice: a case for the staff.
    assert "zebra" in await everything(sessions) and len(await desk.cases()) == 1
    assert await delete_my_data(desk) == replies.DELETED
    left = await everything(sessions)
    for said in ("zebra", "10 PM", "9 PM", "Gates", "Hostel", "hostel_rules", "delete my data", replies.DELETED):
        assert said not in left, said
    assert await desk.cases() == []


async def test_an_emptied_message_keeps_only_what_the_limits_need(sessions, desk) -> None:
    """A list of what may stay, so that a column added later can't stay by accident."""
    await desk.say("private question")
    await desk.run_sql("UPDATE inbound_messages SET failure_reason = 'x', human_offered = true")
    await desk.run_sql("UPDATE answers SET problem = 'x'")
    await delete_my_data(desk)
    async with sessions() as session:
        message, answer = [
            {name for name, value in row.items() if value is not None and value not in ("", [], False)}
            for row in [(await session.scalar(text(f"SELECT to_jsonb(t) FROM {table} t ORDER BY id LIMIT 1")))
                        for table in ("inbound_messages", "answers")]
        ]
        assert await session.scalar(text("SELECT evidence IS NULL FROM answers"))
    assert message == {"id", "channel", "external_message_id", "sender_user_id", "message_type", "sent_at",
                       "received_at", "claimed_at", "status", "intent", "reply_message_id", "erased_at"}
    assert answer == {"id", "inbound_message_id", "found", "attempts", "chat_model", "input_tokens",
                      "output_tokens", "thought_tokens", "duration_ms", "created_at"}


async def test_messages_older_than_a_day_go_at_once_and_the_rest_a_day_later(sessions, desk) -> None:
    await desk.say("old")
    await desk.run_sql(AGE.format("25 hours"))
    await desk.say("new")
    await delete_my_data(desk)
    assert [await count(sessions, "inbound_messages"), await count(sessions, "answers")] == [3, 1]
    await desk.run_sql(AGE.format("23 hours"))
    assert await delete_old_messages(sessions) == 0
    await desk.run_sql(AGE.format("2 hours"))
    assert await delete_old_messages(sessions) == 3
    assert await everything(sessions) == ""


async def test_the_delivery_reports_go_too(sessions, desk) -> None:
    async def report(message_id: str) -> None:
        await desk.run_sql("INSERT INTO message_deliveries (whatsapp_message_id, status, status_at) "
                           f"VALUES ('{message_id}', 'read', now())")

    await desk.say("old")
    await report(desk.sender.sent[-1].message_id)
    await desk.run_sql(AGE.format("25 hours"))
    await desk.say("human")
    await desk.escalations.reply((await desk.cases())[0].id, "Hello")
    await report(desk.sender.sent[-1].message_id)
    await report("of-somebody-else")
    await delete_my_data(desk)
    await report(desk.sender.sent[-1].message_id)  # Of the last message, "Done".
    assert await count(sessions, "message_deliveries") == 2
    await desk.run_sql(AGE.format("25 hours"))
    await delete_old_messages(sessions)
    assert await count(sessions, "message_deliveries") == 1


async def test_only_the_asking_user_is_affected(sessions, desk) -> None:
    await desk.say("private question", user="2")
    await desk.say("human", user="2")
    await desk.say("private question", user="1")
    await desk.say("human", user="1")
    await desk.run_sql("UPDATE inbound_messages SET channel = 'whatsapp' WHERE sender_user_id = '1'")
    await desk.run_sql("UPDATE escalations SET channel = 'whatsapp' WHERE sender = '1'")
    before = await everything(sessions)
    await delete_my_data(desk)
    after = await everything(sessions)
    assert all(row in after for row in before.splitlines())  # Also "1" on the other channel.


async def test_a_new_conversation_starts_from_nothing(sessions, desk) -> None:
    await desk.say("private question")
    await desk.say("human")
    await delete_my_data(desk)
    await desk.say("When?")
    assert "private" not in desk.llm.prompts[-1] and "<conversation>" not in desk.llm.prompts[-1]
    assert await desk.say("human") == replies.PASSED_ON  # The old case is gone.
    details = await desk.escalations.get((await desk.cases())[0].id)
    assert [message.text for message in details.conversation] == ["When?", "human"]


async def test_a_case_whose_message_was_emptied_can_still_be_opened(sessions, desk) -> None:
    # Possible if the user deletes their data while the request is being processed.
    await desk.say("human")
    await desk.run_sql("UPDATE inbound_messages SET erased_at = now(), body = NULL")
    [case] = await desk.cases()
    details = await desk.escalations.get(case.id)
    assert (details.message, details.conversation) == (None, [])


# --- The confirmation ------------------------------------------------------------------


async def test_without_the_question_just_before_nothing_is_deleted(sessions, desk) -> None:
    await desk.say("private question")
    assert await desk.say("delete") == replies.CONFIRM_DELETION  # Not asked yet: ask.
    await desk.say("Hello")
    assert await desk.say("yes") != replies.DELETED
    assert await desk.say("delete") == replies.CONFIRM_DELETION
    await desk.run_sql(AGE.format("31 minutes"))
    assert await desk.say("delete") == replies.CONFIRM_DELETION
    assert "private question" in await everything(sessions)


async def test_a_question_that_never_arrived_cannot_be_confirmed(sessions) -> None:
    class Refuses(MockSender):
        async def send_text(self, *args, **kwargs) -> str:
            raise SendError("refused", code=403)

    desk = Desk(sessions, answers=(draft(),))
    await desk.say("private question")
    desk.inbox._senders = {"telegram": Refuses()}
    await desk.inbox.process_all([await desk.receive("delete my data")])
    desk.inbox._senders = {"telegram": desk.sender}
    assert await desk.say("delete") == replies.CONFIRM_DELETION


async def test_another_user_cannot_confirm(sessions, desk) -> None:
    await desk.say("private question")
    await desk.say("delete my data")
    assert await desk.say("delete", user="2") == replies.CONFIRM_DELETION
    assert "private question" in await everything(sessions)


# --- The limits still hold -----------------------------------------------------------------


async def test_deleting_does_not_reset_the_limits(sessions) -> None:
    desk = Desk(sessions, answers=(draft(),), limits=Limits(100, 2, 450))
    await desk.say("one?")
    await desk.say("two?")
    await delete_my_data(desk)
    assert await desk.say("three?") == replies.USER_DAY_LIMIT

    other = Desk(sessions, answers=(draft(),), limits=Limits(100, 50, 2))
    other.count = 100
    assert await other.say("anything?", user="2") == replies.BOT_DAY_LIMIT


async def test_deleting_does_not_reset_the_minute_limit(sessions) -> None:
    desk = Desk(sessions, limits=Limits(4, 50, 450))
    await desk.say("Hello")
    await delete_my_data(desk)
    await desk.say("Hello")
    assert await desk.say("Hello") == replies.TOO_FAST


async def test_a_repeated_delivery_stays_harmless(sessions, desk) -> None:
    await desk.say("private question")
    await delete_my_data(desk)
    desk.count = 0
    with pytest.raises(ValueError):  # `receive` expects one new message, and there is none.
        await desk.receive("private question")


# --- Failures and simultaneous work ------------------------------------------------------------


async def test_it_never_claims_a_deletion_that_failed(sessions, desk, monkeypatch, caplog) -> None:
    async def fails(*args):
        raise ConnectionError("secret-host")

    await desk.say("private question")
    await desk.say("delete my data")
    with monkeypatch.context() as patch:
        patch.setattr(inbox_module, "erase_user", fails)
        assert await desk.say("delete") == replies.NOT_DELETED
    assert "private question" in await everything(sessions)
    assert "erasing_failed" in caplog.text and "secret-host" not in caplog.text


async def test_a_crash_before_the_reply_repeats_the_deletion_and_replies(sessions) -> None:
    class Crashes(MockSender):
        async def send_text(self, recipient, text, *, reply_to) -> str:
            if text == replies.DELETED:
                raise asyncio.CancelledError  # Not an Exception: like a killed process.
            return await super().send_text(recipient, text, reply_to=reply_to)

    desk = Desk(sessions, Crashes(), answers=(draft(),))
    await desk.say("private question")
    await desk.say("delete my data")
    with pytest.raises(asyncio.CancelledError):
        await desk.say("delete")
    assert "private question" not in await everything(sessions)
    await desk.run_sql("UPDATE inbound_messages SET claimed_at = now() - interval '1 hour'")
    again = Desk(sessions, answers=(draft(),))
    await again.inbox.recover()
    assert [message.text for message in again.sender.sent] == [replies.DELETED]


@pytest.mark.parametrize("age", ["1 hour", "25 hours"])
async def test_a_reply_written_meanwhile_does_not_bring_text_back(sessions, age, caplog) -> None:
    class Waits(FakeLLM):
        started, go_on = None, None

        async def generate(self, *args, **kwargs):
            self.started.set()
            await self.go_on.wait()
            return await super().generate(*args, **kwargs)

    llm = Waits(draft("The gates close at 10 PM."))
    llm.started, llm.go_on = asyncio.Event(), asyncio.Event()
    desk = Desk(sessions, llm=llm)
    slow = await desk.receive("When do the zebra gates close?")
    await desk.run_sql(AGE.format(age))
    answering = asyncio.create_task(desk.inbox.process_all([slow]))
    await llm.started.wait()
    assert await delete_my_data(desk) == replies.DELETED
    llm.go_on.set()
    await answering
    left = await everything(sessions)
    assert "zebra" not in left and "10 PM" not in left
    # The call still counts, unless its message is already gone.
    assert await count(sessions, "answers") == (1 if age == "1 hour" else 0)
    assert "message_processing_failed" not in caplog.text


async def test_a_staff_reply_on_its_way_does_not_bring_the_case_back(sessions) -> None:
    class Waits(MockSender):
        started, go_on = None, None

        async def send_text(self, recipient, text, *, reply_to) -> str:
            if text.startswith(replies.FROM_STAFF):
                self.started.set()
                await self.go_on.wait()
            return await super().send_text(recipient, text, reply_to=reply_to)

    sender = Waits()
    sender.started, sender.go_on = asyncio.Event(), asyncio.Event()
    desk = Desk(sessions, sender)
    await desk.say("human")
    [case] = await desk.cases()
    replying = asyncio.create_task(desk.escalations.reply(case.id, "zebra"))
    await sender.started.wait()
    assert await delete_my_data(desk) == replies.DELETED
    sender.go_on.set()
    assert await replying == "sent"
    assert await desk.cases() == [] and "zebra" not in await everything(sessions)
    assert await desk.escalations.get(case.id) is None


async def test_the_log_says_that_it_happened_but_not_to_whom(sessions, desk, caplog) -> None:
    caplog.set_level("INFO")
    await desk.say("private question", user="987654321")
    await delete_my_data(desk, user="987654321")
    [record] = [record for record in caplog.records if record.message == "user_data_erased"]
    assert record.messages == 2
    assert not any("987654321" in str(vars(record)) for record in caplog.records)


# --- PostgreSQL's own log -------------------------------------------------------------------------


async def test_the_database_does_not_log_rows_or_statements(sessions) -> None:
    wanted = {"log_error_verbosity": "terse", "log_min_error_statement": "panic", "log_parameter_max_length": "0",
              "log_parameter_max_length_on_error": "0", "log_statement": "none", "log_min_duration_statement": "-1"}
    async with sessions() as session:
        rows = await session.execute(text("SELECT name, setting FROM pg_settings WHERE name = ANY(:names)"),
                                     {"names": list(wanted)})
        assert dict(rows.all()) == wanted, "docker compose up -d --wait"
