"""What the bot says to each kind of message."""

import pytest

from app.llm.base import Generation, LLMError
from app.rag.answering import Answer, KnowledgeBaseEmpty
from app.rag.retrieval import Passage
from app.services import replies
from app.services.replies import MAX_QUESTION_CHARACTERS, Responder

pytestmark = [pytest.mark.unit, pytest.mark.anyio]


def make_answer(found: bool = True, sources: list[str] | None = None) -> Answer:
    return Answer(found=found, text="They close at 10 PM.", sources=["Hostel Rules"] if sources is None else sources,
                  passages=[Passage("hostel_rules", "Hostel Rules", 0, "x", 0.8)], raw_text="raw",
                  generation=Generation("raw", 1, 1, 1), chat_model="m", duration_ms=5)


class FakeAnswerer:
    def __init__(self, result) -> None:
        self.result = result
        self.questions: list[str] = []

    async def answer(self, question: str) -> Answer:
        self.questions.append(question)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.mark.parametrize(
    ("message_type", "text", "expected"),
    [
        ("text", "/start", replies.WELCOME),
        ("text", "/start from-a-link", replies.WELCOME),
        ("image", None, replies.TEXT_ONLY_NOTICE),
        ("audio", None, replies.TEXT_ONLY_NOTICE),
        ("text", "x" * (MAX_QUESTION_CHARACTERS + 1), replies.TOO_LONG),
    ],
)
async def test_these_messages_never_reach_the_llm(message_type, text, expected) -> None:
    answerer = FakeAnswerer(make_answer())
    reply = await Responder(answerer).reply(message_type, text)
    assert (reply.text, reply.answer, reply.failure) == (expected, None, None)
    assert answerer.questions == []


@pytest.mark.parametrize(("message_type", "text"), [("text", "  "), ("text", None), ("reaction", None),
                                                     ("unknown", None)])
async def test_these_messages_get_no_reply(message_type, text) -> None:
    assert await Responder(FakeAnswerer(make_answer())).reply(message_type, text) is None


async def test_a_question_gets_the_answer_and_its_sources() -> None:
    answerer = FakeAnswerer(make_answer(sources=["Hostel Rules", "Fee Structure"]))
    reply = await Responder(answerer).reply("text", "  When?  ")
    assert answerer.questions == ["When?"]
    assert reply.text == "They close at 10 PM.\n\nSources: Hostel Rules, Fee Structure"
    assert reply.answer is answerer.result and reply.failure is None


async def test_one_source_and_no_source() -> None:
    assert (await Responder(FakeAnswerer(make_answer())).reply("text", "q")).text.endswith("\n\nSource: Hostel Rules")
    assert (await Responder(FakeAnswerer(make_answer(sources=[]))).reply("text", "q")).text == "They close at 10 PM."


async def test_not_found_is_said_honestly_and_is_not_a_failure() -> None:
    reply = await Responder(FakeAnswerer(make_answer(found=False, sources=[]))).reply("text", "q")
    assert reply.text == replies.NOT_FOUND
    assert reply.answer is not None and reply.failure is None


@pytest.mark.parametrize(("error", "code"), [(LLMError("Gemini chat failed", code=429), 429),
                                              (KnowledgeBaseEmpty("no chunks"), None),
                                              (ConnectionError("secret-host"), None)])
async def test_if_answering_fails_the_user_is_told_and_the_failure_kept(error, code) -> None:
    reply = await Responder(FakeAnswerer(error)).reply("text", "q")
    assert reply.text == replies.UNAVAILABLE
    assert reply.failure.code == code
    assert "secret-host" not in reply.failure.reason


async def test_without_an_llm_the_bot_says_it_is_unavailable() -> None:
    reply = await Responder(None).reply("text", "q")
    assert reply.text == replies.UNAVAILABLE and reply.failure is not None
