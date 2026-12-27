"""Conversation memory and the deletion of old messages, against a real PostgreSQL."""

import asyncio

import pytest
from sqlalchemy import text

from app.services import replies
from app.services.retention import delete_old_messages
from app.messaging import MockSender
from tests.fakes import NOTHING_FOUND, FakeLLM, draft
from tests.integration.desk import Desk

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


@pytest.fixture
def desk(sessions) -> Desk:
    return Desk(sessions, answers=(draft(),))


async def count(sessions, table: str) -> int:
    async with sessions() as session:
        return await session.scalar(text(f"SELECT count(*) FROM {table}"))


# --- Memory ----------------------------------------------------------------------


async def test_the_earlier_question_and_its_answer_are_remembered(desk) -> None:
    await desk.say("When do the gates close?")
    assert "<conversation>" not in desk.llm.prompts[0]
    await desk.say("And on Sunday?")
    assert "<user>When do the gates close?</user>\n<assistant>They close at 10 PM.</assistant>" in desk.llm.prompts[1]
    assert desk.retriever.earlier == [[], ["When do the gates close?"]]


async def test_only_the_last_three_questions_are_remembered_in_order(desk) -> None:
    for number in range(5):
        await desk.say(f"question {number}")
    await desk.say("now")
    shown = [f"question {n}" for n in range(5) if f"<user>question {n}</user>" in desk.llm.prompts[-1]]
    assert shown == ["question 2", "question 3", "question 4"]
    assert desk.retriever.earlier[-1] == ["question 3", "question 4"]


async def test_greetings_and_failed_questions_are_not_context(desk) -> None:
    await desk.say("Hello")
    await desk.say("question 1")
    await desk.run_sql("UPDATE inbound_messages SET status = 'failed' WHERE body = 'question 1'")
    await desk.say("now")
    assert "<conversation>" not in desk.llm.prompts[-1]


async def test_after_half_an_hour_a_new_conversation_begins(desk) -> None:
    await desk.say("question 1")
    await desk.run_sql("UPDATE inbound_messages SET received_at = now() - interval '29 minutes'")
    await desk.say("question 2")
    assert "question 1" in desk.llm.prompts[-1]
    await desk.run_sql("UPDATE inbound_messages SET received_at = now() - interval '31 minutes'")
    await desk.say("question 3")
    assert "<conversation>" not in desk.llm.prompts[-1]


async def test_a_message_answered_late_does_not_know_the_future(desk) -> None:
    first = await desk.receive("question 1")
    await desk.say("question 2")
    await desk.inbox.process_all([first])
    assert "question 2" not in desk.llm.prompts[-1]


@pytest.mark.security
async def test_users_never_see_each_others_conversation(sessions) -> None:
    class Slow(FakeLLM):
        async def generate(self, *args, **kwargs):
            await asyncio.sleep(0.01)  # Let the users overtake each other.
            return await super().generate(*args, **kwargs)

    desk = Desk(sessions, llm=Slow())
    for turn in range(3):
        ids = [await desk.receive(f"user{user} turn{turn}", user=f"{user}") for user in range(8)]
        await asyncio.gather(*(desk.inbox.process_all([message_id]) for message_id in ids))
    for prompt in desk.llm.prompts:
        own = prompt.rpartition("Question: user")[2][0]
        assert {f"user{user}" for user in range(8) if f"user{user}" in prompt} == {f"user{own}"}
    # The second and third prompt of each user do remember.
    assert sum("turn0" in prompt and "turn1" in prompt for prompt in desk.llm.prompts) == 16


@pytest.mark.security
async def test_the_same_id_on_another_channel_is_another_user(desk) -> None:
    await desk.say("private question")
    await desk.run_sql("UPDATE inbound_messages SET channel = 'whatsapp'")
    await desk.say("now")
    assert "private" not in desk.llm.prompts[-1]


async def test_yes_after_the_offer_opens_a_case(sessions) -> None:
    desk = Desk(sessions, answers=(NOTHING_FOUND,))
    await desk.say("When does the library close?")
    assert await desk.say("yes please") == replies.PASSED_ON
    await desk.escalations.close((await desk.cases())[0].id)
    assert await desk.say("yes") == replies.NOT_FOUND  # The offer was already accepted.


async def test_without_its_memory_the_bot_still_answers(desk, monkeypatch, caplog) -> None:
    async def fails(*args):
        raise ConnectionError("secret-host")

    monkeypatch.setattr("app.services.inbox.recent_context", fails)
    assert await desk.say("When?") == "They close at 10 PM.\n\nSource: Hostel Rules"
    assert "history_unavailable" in caplog.text and "secret-host" not in caplog.text


# --- Deleting old messages ---------------------------------------------------------


OLD = "UPDATE inbound_messages SET received_at = now() - interval '{} days'"


async def test_old_messages_are_deleted_with_their_answers(sessions, desk) -> None:
    await desk.say("question 1")
    await desk.run_sql(OLD.format(31))
    await desk.say("question 2")
    await desk.run_sql("INSERT INTO message_deliveries (whatsapp_message_id, status, status_at) VALUES "
                       "('old', 'read', now() - interval '31 days'), ('new', 'read', now())")
    assert await delete_old_messages(sessions) == 1
    assert [await count(sessions, table) for table in ("inbound_messages", "answers", "message_deliveries")] == [1, 1, 1]
    assert await delete_old_messages(sessions) == 0


async def test_messages_of_29_days_stay(sessions, desk) -> None:
    await desk.say("question 1")
    await desk.run_sql(OLD.format(29))
    assert await delete_old_messages(sessions) == 0


async def test_the_conversation_of_an_unfinished_case_stays(sessions, desk) -> None:
    await desk.say("question 1")
    await desk.say("human")
    await desk.say("question 1", user="2")
    await desk.run_sql(OLD.format(31))
    assert await delete_old_messages(sessions) == 1  # Only the other user's.
    [case] = await desk.cases()
    assert len((await desk.escalations.get(case.id)).conversation) == 2
    await desk.escalations.close(case.id)
    assert await delete_old_messages(sessions) == 2
    assert await desk.cases() == []
