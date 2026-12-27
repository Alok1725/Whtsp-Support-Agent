"""The Gemini adapter with the real SDK over a fake transport: nothing is sent."""

import json

import httpx2
import pytest

from app.llm.base import LLMError
from app.llm.gemini import ATTEMPTS, BATCH_SIZE, Gemini

pytestmark = [pytest.mark.unit, pytest.mark.anyio]

KEY = "key-for-tests"


class FakeGoogle:
    def __init__(self, *outcomes) -> None:
        self.outcomes = list(outcomes)
        self.requests: list[httpx2.Request] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        outcome = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(outcome, Exception):
            raise outcome
        if callable(outcome):
            outcome = outcome(json.loads(request.content))
        status, body = outcome
        return httpx2.Response(status, json=body)

    def client(self) -> Gemini:
        return Gemini(KEY, chat_model="chat-model", embedding_model="gemini-embedding-2",
                      transport=httpx2.MockTransport(self.handle), retry_delay=0.001)

    def body(self, index: int = 0) -> dict:
        return json.loads(self.requests[index].content)


def vectors(body: dict) -> tuple[int, dict]:
    return 200, {"embeddings": [{"values": [0.5] * 768} for _ in body["requests"]]}


SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}}


def completed(text: str = "Hi", status: str = "completed") -> tuple[int, dict]:
    steps = [{"type": "model_output", "content": [{"type": "text", "text": text}]}] if text else []
    return 200, {"id": "i", "status": status, "steps": steps,
                 "usage": {"total_input_tokens": 50, "total_output_tokens": 7, "total_thought_tokens": 3}}


def failure(code: int) -> tuple[int, dict]:
    return code, {"error": {"code": code, "message": f"why {KEY}", "status": "X"}}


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
