"""The Gemini adapter with the real SDK over a fake transport: nothing is sent."""

import asyncio
import json

import httpx2
import pytest

from app.llm.base import LLMError
from app.llm.gemini import (
    ATTEMPT_SECONDS,
    ATTEMPTS,
    BATCH_SIZE,
    RETRY_DELAYS,
    TOTAL_SECONDS,
    Gemini,
)

pytestmark = [pytest.mark.unit, pytest.mark.anyio]

KEY = "key-for-tests"


class FakeGoogle:
    def __init__(self, *outcomes) -> None:
        self.outcomes = list(outcomes)
        self.requests: list[httpx2.Request] = []
        self.waits: list[float] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        outcome = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(outcome, Exception):
            raise outcome
        if callable(outcome):
            outcome = outcome(json.loads(request.content))
        status, body, *headers = outcome
        return httpx2.Response(status, json=body, headers=headers[0] if headers else None)

    def client(self, **options) -> Gemini:
        async def sleep(seconds: float) -> None:
            self.waits.append(seconds)

        return Gemini(KEY, chat_model="chat-model", embedding_model="gemini-embedding-2",
                      transport=httpx2.MockTransport(self.handle), **{"sleep": sleep} | options)

    def body(self, index: int = 0) -> dict:
        return json.loads(self.requests[index].content)


def vectors(body: dict) -> tuple[int, dict]:
    return 200, {"embeddings": [{"values": [0.5] * 768} for _ in body["requests"]]}


SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}}


def completed(text: str = "Hi", status: str = "completed") -> tuple[int, dict]:
    steps = [{"type": "model_output", "content": [{"type": "text", "text": text}]}] if text else []
    return 200, {"id": "i", "status": status, "steps": steps,
                 "usage": {"total_input_tokens": 50, "total_output_tokens": 7, "total_thought_tokens": 3}}


def failure(code: int, retry_after: str | None = None) -> tuple[int, dict, dict]:
    headers = {"Retry-After": retry_after} if retry_after else {}
    return code, {"error": {"code": code, "message": f"why {KEY}", "status": "X"}}, headers


async def test_a_question_and_documents_get_different_task_prefixes() -> None:
    google = FakeGoogle(vectors)
    gemini = google.client()
    [vector] = await gemini.embed_queries(["When?"])
    assert len(vector) == 768
    assert len(await gemini.embed_documents([("Hostel", "Gates close."), ("Fees", "Pay.")])) == 2
    texts = [[item["content"]["parts"][0]["text"] for item in google.body(i)["requests"]] for i in (0, 1)]
    assert texts == [["task: search result | query: When?"],
                     ["title: Hostel | text: Gates close.", "title: Fees | text: Pay."]]
    assert google.body()["requests"][0]["outputDimensionality"] == 768


async def test_documents_are_sent_in_batches() -> None:
    google = FakeGoogle(vectors)
    result = await google.client().embed_documents([("T", str(n)) for n in range(BATCH_SIZE + 1)])
    assert [len(google.body(i)["requests"]) for i in range(2)] == [BATCH_SIZE, 1]
    assert len(result) == BATCH_SIZE + 1


@pytest.mark.parametrize("body", [{"embeddings": []}, {"embeddings": [{"values": [0.5] * 10}]}, {}])
async def test_unusable_embeddings_are_an_error(body) -> None:
    with pytest.raises(LLMError):
        await FakeGoogle((200, body)).client().embed_queries(["When?"])


async def test_generating_an_answer() -> None:
    google = FakeGoogle(completed("At 10 PM. [S1]"))
    result = await google.client().generate("Be brief.", "Question: When?", schema=SCHEMA)
    assert (result.text, result.input_tokens, result.output_tokens, result.thought_tokens) == (
        "At 10 PM. [S1]", 50, 7, 3)
    assert google.body()["response_format"] == {"type": "text", "mime_type": "application/json", "schema": SCHEMA}
    body = google.body()
    assert (body["system_instruction"], body["input"], body["store"]) == (
        "Be brief.", "Question: When?", False)


async def test_an_empty_answer_is_an_error() -> None:
    with pytest.raises(LLMError):
        await FakeGoogle(completed("", "incomplete")).client().generate("s", "p", schema=SCHEMA)


OPERATIONS = {
    "embed": lambda gemini: gemini.embed_queries(["q"]),
    "chat": lambda gemini: gemini.generate("s", "p", schema=SCHEMA),
}


@pytest.mark.parametrize("operation", OPERATIONS)
@pytest.mark.parametrize("outcome", [failure(429), failure(503), failure(400), failure(401),
                                     httpx2.ConnectError(KEY), httpx2.ReadTimeout(KEY)])
async def test_every_failure_becomes_our_own_error(operation: str, outcome) -> None:
    # The SDK raises unrelated types for chat, for embeddings and for the network.
    google = FakeGoogle(outcome)
    with pytest.raises(LLMError) as error:
        await OPERATIONS[operation](google.client())
    code = outcome[0] if isinstance(outcome, tuple) else None
    assert error.value.code == code
    assert KEY not in f"{error.value!r} {error.value.__cause__!r}"
    if code in (429, 503):
        assert len(google.requests) == ATTEMPTS
    if code in (400, 401):
        assert len(google.requests) == 1


@pytest.mark.parametrize("operation", OPERATIONS)
async def test_a_short_outage_is_survived(operation: str) -> None:
    success = vectors if operation == "embed" else completed()
    assert await OPERATIONS[operation](FakeGoogle(failure(503), success).client())


# --- Retries (6.1) -----------------------------------------------------------------


@pytest.mark.parametrize("operation", OPERATIONS)
async def test_an_overloaded_service_is_asked_again_soon_whatever_it_says(operation: str) -> None:
    # The SDK's own retry slept for the whole Retry-After: replies took 32 seconds.
    success = vectors if operation == "embed" else completed()
    google = FakeGoogle(*[failure(503, "30")] * 3, success)
    assert await OPERATIONS[operation](google.client())
    first, second, third = google.waits
    assert 1 <= first <= 1.5 and 2 <= second <= 3 and 4 <= third <= 6


@pytest.mark.parametrize("operation", OPERATIONS)
async def test_a_dropped_connection_is_tried_again(operation: str) -> None:
    success = vectors if operation == "embed" else completed()
    google = FakeGoogle(httpx2.ConnectError(KEY), success)
    assert await OPERATIONS[operation](google.client())
    assert len(google.requests) == 2


async def test_a_quota_is_waited_for_only_if_there_is_time() -> None:
    google = FakeGoogle(failure(429, "5"), completed())
    assert await OPERATIONS["chat"](google.client())
    assert google.waits == [5]
    google = FakeGoogle(failure(429, "30"), completed())
    with pytest.raises(LLMError) as error:
        await OPERATIONS["chat"](google.client())
    assert (error.value.code, len(google.requests), google.waits) == (429, 1, [])


@pytest.mark.parametrize("value", ["Wed, 30 Dec 2026 10:00:00 GMT", "-5", "nan", "0"])
async def test_an_unusable_waiting_time_is_ignored(value: str) -> None:
    google = FakeGoogle(failure(429, value), completed())
    assert await OPERATIONS["chat"](google.client())
    assert 1 <= google.waits[0] <= 1.5


async def test_all_attempts_together_have_a_time_limit() -> None:
    class Hangs(FakeGoogle):
        async def handle(self, request):
            self.requests.append(request)
            if len(self.requests) == 1:
                return httpx2.Response(503, json={})
            await asyncio.sleep(30)

    google = Hangs()
    started = asyncio.get_running_loop().time()
    with pytest.raises(LLMError, match="TimeoutError"):
        await OPERATIONS["chat"](google.client(total_seconds=2, sleep=lambda _: asyncio.sleep(0)))
    assert 1.5 < asyncio.get_running_loop().time() - started < 4 and len(google.requests) == 2


class HangsFirst(FakeGoogle):
    """The first request gets no answer, the others the outcomes."""

    async def handle(self, request):
        if not self.requests:
            self.requests.append(request)
            await asyncio.sleep(30)
        return super().handle(request)


@pytest.mark.parametrize("operation", OPERATIONS)
async def test_one_hanging_attempt_leaves_time_for_another(operation: str, caplog) -> None:
    # Without a limit for each attempt, 4 of 114 questions got no answer.
    google = HangsFirst(vectors if operation == "embed" else completed())
    started = asyncio.get_running_loop().time()
    assert await OPERATIONS[operation](google.client(attempt_seconds=0.5))
    assert asyncio.get_running_loop().time() - started < 3
    assert len(google.requests) == 2 and 1 <= google.waits[0] <= 1.5
    [failed] = [record for record in caplog.records if record.message == "llm_attempt_failed"]
    assert (failed.error_type, failed.error_code) == ("TimeoutError", None)


async def test_the_limits_leave_room_for_a_second_attempt() -> None:
    assert ATTEMPT_SECONDS + 1.5 * RETRY_DELAYS[0] < TOTAL_SECONDS <= 20
    assert ATTEMPT_SECONDS >= 10  # 7 of 845 good answers took longer.


async def test_no_retry_that_would_start_too_late() -> None:
    google = FakeGoogle(failure(503), completed())
    with pytest.raises(LLMError):
        await OPERATIONS["chat"](google.client(total_seconds=0.9))
    assert (len(google.requests), google.waits) == (1, [])


async def test_every_failed_attempt_is_logged_without_its_message(caplog) -> None:
    caplog.set_level("INFO")
    google = FakeGoogle(failure(503, "30"), completed())
    await OPERATIONS["chat"](google.client())
    [failed] = [record for record in caplog.records if record.message == "llm_attempt_failed"]
    assert (failed.operation, failed.attempt, failed.error_code, failed.retry_after_s) == ("chat", 1, 503, 30)
    assert failed.wait_s == round(google.waits[0], 1) and failed.duration_ms >= 0
    [later] = [record for record in caplog.records if record.message == "llm_retry_succeeded"]
    assert (later.operation, later.attempt) == ("chat", 2)
    assert KEY not in str([vars(record) for record in caplog.records])
    caplog.clear()
    google = FakeGoogle(failure(400))
    with pytest.raises(LLMError):
        await OPERATIONS["chat"](google.client())
    [failed] = [record for record in caplog.records if record.message == "llm_attempt_failed"]
    assert (failed.wait_s, failed.retry_after_s) == (None, None)


async def test_a_call_that_works_at_once_logs_nothing(caplog) -> None:
    caplog.set_level("INFO", logger="app")
    await OPERATIONS["chat"](FakeGoogle(completed()).client())
    assert [record.message for record in caplog.records if record.name.startswith("app")] == []


async def test_a_mistake_in_our_code_is_not_repeated() -> None:
    google = FakeGoogle(completed())
    with pytest.raises(LLMError):
        await google.client().generate("s", object(), schema=SCHEMA)
    assert google.waits == []


async def test_shutting_down_is_not_turned_into_an_error() -> None:
    class Hangs(FakeGoogle):
        async def handle(self, request):
            await asyncio.sleep(30)

    task = asyncio.create_task(OPERATIONS["chat"](Hangs().client()))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
