"""The workflow without a database or network: routes, replies and failures."""

import asyncio
import logging

import pytest
from langchain_core.tracers.context import _tracing_v2_is_enabled
from langsmith._internal import _context
from langsmith.utils import get_env_var

from app.llm.base import LLMError
from app.rag.prompt import NOT_FOUND_MESSAGE
from app.rag.retrieval import KnowledgeBaseEmpty
from app.services import replies
from app.services.replies import MAX_QUESTION_CHARACTERS
from app.workflow.graph import Workflow
from app.workflow.state import State
from tests.fakes import PASSAGES, FakeLLM, FakeRetriever

pytestmark = [pytest.mark.unit, pytest.mark.anyio]

ANSWER_PATH = ["validate", "classify", "retrieve", "prepare", "generate", "read_answer"]


async def run(workflow: Workflow, text: str | None, message_type: str = "text") -> tuple[list[str], State]:
    """The nodes that ran, in order, and what they wrote."""
    path, written = [], {}
    async for update in workflow.graph.astream({"message_type": message_type, "text": text}, stream_mode="updates"):
        for node, values in update.items():
            path.append(node)
            written |= values or {}
    return path, written


# --- Routes ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message_type", "text", "path", "expected"),
    [
        ("text", "/start", ["validate"], replies.WELCOME),
        ("text", "/start from-a-link", ["validate"], replies.WELCOME),
        ("image", None, ["validate"], replies.TEXT_ONLY_NOTICE),
        ("audio", None, ["validate"], replies.TEXT_ONLY_NOTICE),
        ("text", "x" * (MAX_QUESTION_CHARACTERS + 1), ["validate"], replies.TOO_LONG),
        ("text", "Hello!", ["validate", "classify", "reply_directly"], replies.GREETING),
        ("text", "thank you", ["validate", "classify", "reply_directly"], replies.YOU_ARE_WELCOME),
        ("text", "I want to talk to a human", ["validate", "classify", "reply_directly"], replies.NO_HUMAN_YET),
    ],
)
async def test_these_messages_never_reach_the_llm(message_type, text, path, expected) -> None:
    llm, retriever = FakeLLM(), FakeRetriever()
    workflow = Workflow(llm, retriever)
    assert (await run(workflow, text, message_type))[0] == path
    reply = await workflow.reply(message_type, text)
    assert (reply.text, reply.answer, reply.failure) == (expected, None, None)
    assert (retriever.questions, llm.prompts) == ([], [])


@pytest.mark.parametrize(("message_type", "text"), [("text", "  "), ("text", None), ("reaction", None),
                                                    ("unknown", None)])
async def test_these_messages_get_no_reply(message_type, text) -> None:
    assert await Workflow(FakeLLM(), FakeRetriever()).reply(message_type, text) is None


async def test_a_question_goes_through_every_step() -> None:
    llm, retriever = FakeLLM("They close at 10 PM. [S1]"), FakeRetriever()
    path, _ = await run(Workflow(llm, retriever), "  When?  ")
    assert path == ANSWER_PATH
    assert retriever.questions == ["When?"]
    [prompt] = llm.prompts
    assert PASSAGES[0].text in prompt and "Question: When?" in prompt


async def test_nodes_write_only_known_fields() -> None:
    # LangGraph drops a misspelt field without an error.
    workflow = Workflow(FakeLLM(), FakeRetriever())
    known = set(State.__annotations__)
    for text in ("When?", "hi", "/start"):
        state: State = {"message_type": "text", "text": text}
        for node in (await run(workflow, text))[0]:
            written = await getattr(workflow, f"_{node}")(state)
            assert written and set(written) <= known, node
            state |= written


# --- Replies ---------------------------------------------------------------------


async def test_the_answer_names_its_sources() -> None:
    llm = FakeLLM("At 10 PM [S1]. Fees are due in July [S2].")
    reply = await Workflow(llm, FakeRetriever()).reply("text", "q")
    assert reply.text == "At 10 PM. Fees are due in July.\n\nSources: Hostel Rules, Fee Structure"
    assert (reply.intent, reply.failure) == ("question", None)
    assert (reply.answer.found, reply.answer.generation.text) == (True, llm.answer)
    assert (reply.answer.passages, reply.answer.chat_model) == (PASSAGES, "fake-chat")
    assert reply.duration_ms >= 0


@pytest.mark.parametrize(("raw", "expected"), [("At 10 PM. [S1]", "At 10 PM.\n\nSource: Hostel Rules"),
                                               ("At 10 PM.", "At 10 PM.")])
async def test_one_source_and_no_source(raw, expected) -> None:
    assert (await Workflow(FakeLLM(raw), FakeRetriever()).reply("text", "q")).text == expected


async def test_not_found_is_said_honestly_and_is_not_a_failure() -> None:
    reply = await Workflow(FakeLLM(NOT_FOUND_MESSAGE), FakeRetriever()).reply("text", "q")
    assert reply.text == replies.NOT_FOUND
    assert reply.answer.found is False and reply.failure is None


async def test_the_bot_does_not_claim_that_a_human_will_come() -> None:
    reply = await Workflow(FakeLLM(), FakeRetriever()).reply("text", "talk to a human")
    assert reply.intent == "human_request"
    assert "cannot connect" in reply.text


# --- Failures --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("llm", "retriever", "code", "node"),
    [
        (FakeLLM(), FakeRetriever(LLMError("Gemini embedding failed", code=503)), 503, "retrieve"),
        (FakeLLM(), FakeRetriever(KnowledgeBaseEmpty("no chunks")), None, "retrieve"),
        (FakeLLM(), FakeRetriever(ConnectionError("secret-host")), None, "retrieve"),
        (FakeLLM(generate_error=LLMError("Gemini chat failed", code=429)), FakeRetriever(), 429, "generate"),
        (None, None, None, "retrieve"),
    ],
)
async def test_a_failing_step_is_told_to_the_user_and_kept(llm, retriever, code, node, caplog) -> None:
    reply = await Workflow(llm, retriever).reply("text", "What are the fees?")
    assert (reply.text, reply.intent, reply.answer) == (replies.UNAVAILABLE, "question", None)
    assert reply.failure.code == code and reply.failure.reason
    [record] = [record for record in caplog.records if record.message == "answering_failed"]
    assert record.node == node
    assert "secret-host" not in caplog.text + reply.failure.reason
    assert "What are the fees" not in caplog.text


async def test_without_an_llm_the_bot_still_greets() -> None:
    assert (await Workflow(None, None).reply("text", "hi")).text == replies.GREETING


async def test_shutting_down_stops_a_run_instead_of_failing_it() -> None:
    # Then the message stays "processing" and is answered after the restart.
    class Slow(FakeRetriever):
        async def find(self, question):
            await asyncio.sleep(30)

    task = asyncio.create_task(Workflow(FakeLLM(), Slow()).reply("text", "q"))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


# --- Isolation and privacy ---------------------------------------------------------


async def test_simultaneous_messages_do_not_mix() -> None:
    class Echo(FakeLLM):
        async def generate(self, system_instruction, prompt):
            await asyncio.sleep(0.01)
            self.answer = prompt.rpartition("Question: ")[2]
            return await super().generate(system_instruction, prompt)

    workflow = Workflow(Echo(), FakeRetriever())
    questions = [f"fee {n}" for n in range(10)]
    found = await asyncio.gather(*(workflow.reply("text", question) for question in questions))
    assert [reply.text for reply in found] == questions


@pytest.fixture
def tracing_switched_on(monkeypatch):
    """The environment of someone who uses LangSmith in another project."""
    monkeypatch.setattr(_context, "_GLOBAL_TRACING_ENABLED", None)
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "fake")
    get_env_var.cache_clear()  # LangSmith remembers earlier values.
    yield
    monkeypatch.undo()
    get_env_var.cache_clear()


@pytest.mark.security
async def test_questions_are_never_traced_to_langsmith(tracing_switched_on) -> None:
    # LangGraph brings a client that uploads every run, with its text.
    assert _tracing_v2_is_enabled() is True  # Otherwise this test proves nothing.
    Workflow(FakeLLM(), FakeRetriever())
    assert _tracing_v2_is_enabled() is False


@pytest.mark.security
async def test_the_log_describes_the_run_but_not_its_text(caplog) -> None:
    caplog.set_level(logging.INFO)
    await Workflow(FakeLLM("private answer [S1]"), FakeRetriever()).reply("text", "private question")
    [record] = [record for record in caplog.records if record.message == "workflow_finished"]
    assert (record.intent, record.found, record.cited, record.best_score) == ("question", True, 1, 0.81)
    assert (record.input_tokens, record.output_tokens) == (100, 10)
    assert "private" not in caplog.text + str([record.__dict__ for record in caplog.records])
