"""Limits against too many messages, against a real PostgreSQL, with a fake model."""

import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.database.models import InboundMessage
from app.main import create_app
from app.services import replies
from app.services.limits import Limits
from app.telegram.updates import TelegramMessage
from tests.fakes import INVENTED, FakeLLM, draft
from tests.integration.desk import NOW, Desk

pytestmark = [pytest.mark.integration, pytest.mark.security, pytest.mark.anyio]

ANSWER = "They close at 10 PM.\n\nSource: Hostel Rules"
WIDE = 1_000


def make(sessions, *, minute: int = WIDE, day: int = WIDE, calls: int = WIDE, answers=(draft(),)) -> Desk:
    return Desk(sessions, answers=answers, limits=Limits(minute, day, calls))


async def at(desk: Desk, second: float, content: str = "When?", user: str = "1", type: str = "text") -> str | None:
    """The reply to a message sent at this second, or None for silence."""
    desk.count += 1
    message = TelegramMessage(f"{user}:{desk.count}", user, type, content, NOW + timedelta(seconds=second))
    before = len(desk.sender.sent)
    await desk.inbox.process_all(await desk.inbox.store("telegram", [message]))
    sent = list(desk.sender.sent)[before:]
    assert len(sent) <= 1
    return sent[0].text if sent else None


async def stored(sessions) -> list[InboundMessage]:
    async with sessions() as session:
        return list(await session.scalars(select(InboundMessage).order_by(InboundMessage.id)))


# --- Messages a minute -------------------------------------------------------------


async def test_one_notice_and_then_silence(sessions) -> None:
    desk = make(sessions, minute=3)
    assert [await at(desk, second) for second in range(6)] == [ANSWER] * 3 + [replies.TOO_FAST, None, None]
    assert len(desk.llm.prompts) == len(desk.retriever.questions) == 3  # Nothing was spent on the rest.
    rows = await stored(sessions)
    assert [row.limited for row in rows] == [None] * 3 + ["minute"] * 3
    assert [row.status for row in rows] == ["answered"] * 4 + ["ignored"] * 2


async def test_the_window_moves_with_the_messages(sessions) -> None:
    desk = make(sessions, minute=2)
    assert [await at(desk, second) for second in (0, 30, 59)] == [ANSWER, ANSWER, replies.TOO_FAST]
    # At second 60 the first has left the window, but the ones of 30 and 59 are in it.
    assert await at(desk, 60) is None
    assert await at(desk, 120) == ANSWER  # Those of 60 and 120: the window excludes its start.


async def test_a_message_exactly_a_minute_later_is_allowed(sessions) -> None:
    desk = make(sessions, minute=1)
    assert [await at(desk, second) for second in (0, 60, 119.9)] == [ANSWER, ANSWER, replies.TOO_FAST]


async def test_no_double_amount_around_a_full_minute(sessions) -> None:
    desk = make(sessions, minute=3)
    answered = [await at(desk, second) == ANSWER for second in (57, 58, 59, 61, 62, 63)]
    assert answered == [True] * 3 + [False] * 3


async def test_a_new_flood_gets_a_new_notice(sessions) -> None:
    desk = make(sessions, minute=1)
    assert [await at(desk, second) for second in (0, 1, 2, 300, 301, 302)] == [ANSWER, replies.TOO_FAST, None] * 2


async def test_users_do_not_use_up_each_others_limit(sessions) -> None:
    desk = make(sessions, minute=2, day=2)
    for second in range(5):
        await at(desk, second, user="1")
    assert await at(desk, 5, user="2") == ANSWER
    await desk.run_sql("UPDATE inbound_messages SET channel = 'whatsapp' WHERE sender_user_id = '1'")
    assert await at(desk, 6, user="1") == ANSWER  # The same ID on another channel is someone else.


async def test_every_kind_of_message_counts(sessions) -> None:
    desk = make(sessions, minute=2)
    assert await at(desk, 0, "Hello") == replies.GREETING
    assert await at(desk, 1, type="sticker") == replies.TEXT_ONLY_NOTICE
    assert await at(desk, 2, "human") == replies.TOO_FAST
    assert await desk.cases() == []


async def test_many_at_once_get_no_more_than_the_limit(sessions) -> None:
    desk = make(sessions, minute=4)
    ids = [await desk.receive("When?") for _ in range(20)]
    await asyncio.gather(*(desk.inbox.process_all([message_id]) for message_id in ids))
    texts = [sent.text for sent in desk.sender.sent]
    assert (texts.count(ANSWER), texts.count(replies.TOO_FAST), len(texts)) == (4, 1, 5)


async def test_a_restart_forgets_nothing(sessions) -> None:
    await at(make(sessions, minute=1), 0)
    desk = make(sessions, minute=1)
    desk.count = 1
    assert await at(desk, 1) == replies.TOO_FAST


async def test_messages_that_waited_for_the_bot_are_no_flood(sessions) -> None:
    # Sent over hours while the bot was off, received at the same moment.
    desk = make(sessions, minute=2)
    waiting = [TelegramMessage(f"1:{n}", "1", "text", "When?", NOW + timedelta(hours=n)) for n in range(5)]
    await desk.inbox.process_all(await desk.inbox.store("telegram", waiting))
    assert [sent.text for sent in desk.sender.sent] == [ANSWER] * 5


# --- Questions a day ---------------------------------------------------------------


async def test_the_daily_limit_of_a_user(sessions) -> None:
    desk = make(sessions, day=2)
    assert [await desk.say("When?") for _ in range(3)] == [ANSWER, ANSWER, replies.USER_DAY_LIMIT]
    assert await at(desk, 0) is None  # One notice.
    assert len(desk.llm.prompts) == 2
    assert [row.limited for row in await stored(sessions)] == [None, None, "user_day", "user_day"]
    assert await desk.say("When?", user="2") == ANSWER


async def test_whoever_is_limited_can_still_greet_and_reach_a_person(sessions, owner_sessions) -> None:
    for limits, notice in (({"day": 1}, replies.USER_DAY_LIMIT), ({"calls": 1}, replies.BOT_DAY_LIMIT)):
        desk = make(sessions, **limits)
        async with owner_sessions.begin() as session:
            await session.execute(text("TRUNCATE inbound_messages, answers, escalations"))
        await desk.say("When?")
        assert await desk.say("When?") == notice
        assert await desk.say("Hello") == replies.GREETING
        assert await desk.say("I want to talk to a person") == replies.PASSED_ON


async def test_only_questions_count_for_the_day(sessions) -> None:
    desk = make(sessions, day=1)
    for content in ("Hello", "thanks", "human"):
        await desk.say(content)
    assert await desk.say("When?") == ANSWER
    # Refused questions don't count either, or the limit would never end.
    await desk.say("When?")
    await desk.run_sql("UPDATE inbound_messages SET received_at = now() - interval '25 hours' WHERE limited IS NULL")
    assert await desk.say("When?") == ANSWER


async def test_the_daily_notice_comes_again_after_an_hour(sessions) -> None:
    desk = make(sessions, day=1)
    await desk.say("When?")
    assert await desk.say("When?") == replies.USER_DAY_LIMIT
    await desk.run_sql("UPDATE inbound_messages SET received_at = received_at - interval '59 minutes'")
    assert await at(desk, 0) is None
    await desk.run_sql("UPDATE inbound_messages SET received_at = received_at - interval '2 minutes'")
    assert await at(desk, 0) == replies.USER_DAY_LIMIT


async def test_a_refused_question_is_no_context_for_the_next(sessions) -> None:
    desk = make(sessions, day=1)
    await desk.say("secret topic")
    await desk.say("refused topic")
    await desk.run_sql("UPDATE inbound_messages SET received_at = now() - interval '25 hours' WHERE limited IS NULL")
    await desk.say("When?")
    assert "refused topic" not in desk.llm.prompts[-1]


# --- Calls a day, for the whole bot --------------------------------------------------


async def test_the_whole_bot_stops_at_its_number_of_calls(sessions) -> None:
    desk = make(sessions, calls=3, answers=(INVENTED,))  # Rejected twice: two calls per question.
    await desk.say("When?", user="1")
    await desk.say("When?", user="2")
    assert len(desk.llm.prompts) == 4  # The third call was still allowed, and its second try.
    assert await desk.say("When?", user="3") == replies.BOT_DAY_LIMIT
    assert await at(desk, 0, user="3") is None
    assert await at(desk, 0, user="4") == replies.BOT_DAY_LIMIT  # Everyone is told once.
    assert len(desk.llm.prompts) == 4
    await desk.run_sql("UPDATE answers SET created_at = now() - interval '25 hours'")
    await desk.say("When?", user="3")
    assert len(desk.llm.prompts) == 6


# --- Failures ------------------------------------------------------------------------


async def test_if_the_check_fails_the_bot_still_answers(sessions, monkeypatch, caplog) -> None:
    desk = make(sessions, minute=1)

    async def fails(*args):
        raise ConnectionError("secret-host")

    monkeypatch.setattr("app.services.limits.Limiter.check", fails)
    assert [await at(desk, 0), await at(desk, 1)] == [ANSWER, ANSWER]
    assert "limit_check_failed" in caplog.text and "secret-host" not in caplog.text


async def test_the_log_says_who_was_limited_only_by_our_own_id(sessions, caplog) -> None:
    caplog.set_level("INFO")
    desk = make(sessions, minute=1)
    await at(desk, 0, "private words", user="987654321")
    caplog.clear()
    await at(desk, 1, "private words", user="987654321")
    [record] = [record for record in caplog.records if record.message == "message_limited"]
    assert (record.limit, record.notice) == ("minute", True)
    assert not any("987654321" in str(r.__dict__) or "private" in str(r.__dict__) for r in caplog.records)


async def test_the_database_knows_only_our_limits(sessions) -> None:
    desk = make(sessions)
    await desk.receive("When?")
    with pytest.raises(IntegrityError, match="known_limit"):
        await desk.run_sql("UPDATE inbound_messages SET limited = 'other'")


async def test_the_limits_come_from_the_settings(sessions, test_settings) -> None:
    app = create_app(test_settings.model_copy(update={
        "user_messages_per_minute": 1, "user_questions_per_day": 2, "bot_calls_per_day": 3}), llm=FakeLLM())
    assert app.state.inbox._limiter._limits == Limits(1, 2, 3)
    await app.state.engine.dispose()
