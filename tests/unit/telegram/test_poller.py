"""The polling loop: save first, confirm afterwards, survive failures."""

import pytest

from app.messaging import SendError
from app.telegram.poller import MAX_BACKOFF, poll_forever
from tests.telegram_payloads import update

pytestmark = [pytest.mark.unit, pytest.mark.anyio]


class Finished(BaseException):
    """Ends the endless loop. Like a cancellation, it isn't an Exception."""


class FakeClient:
    def __init__(self, *batches) -> None:
        self.batches = list(batches)
        self.offsets: list[int | None] = []

    async def get_updates(self, offset: int | None) -> list[dict]:
        self.offsets.append(offset)
        if not self.batches:
            raise Finished
        batch = self.batches.pop(0)
        if isinstance(batch, Exception):
            raise batch
        return batch


class FakeInbox:
    def __init__(self, *errors) -> None:
        self.errors = list(errors)
        self.stored: list[tuple[str, str]] = []
        self.processed: list[int] = []

    async def store(self, channel: str, messages: list) -> list[int]:
        if self.errors:
            raise self.errors.pop(0)
        self.stored += [(channel, message.text) for message in messages]
        return list(range(1, len(messages) + 1))

    async def process_all(self, ids: list[int]) -> None:
        self.processed += ids


async def run(client: FakeClient, inbox: FakeInbox) -> list[float]:
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    with pytest.raises(Finished):
        await poll_forever(client, inbox, sleep=sleep)
    return waits


async def test_messages_are_stored_processed_and_confirmed() -> None:
    client, inbox = FakeClient([update("a", update_id=10), update("b", update_id=11)], []), FakeInbox()
    assert await run(client, inbox) == []
    assert inbox.stored == [("telegram", "a"), ("telegram", "b")]
    assert inbox.processed == [1, 2]
    assert client.offsets == [None, 12, 12]  # An empty answer keeps the offset.


async def test_messages_that_could_not_be_saved_are_not_confirmed() -> None:
    batch = [update("a", update_id=10)]
    client, inbox = FakeClient(batch, batch), FakeInbox(ConnectionError("database down"))
    waits = await run(client, inbox)
    assert client.offsets == [None, None, 11]  # Asked for the same updates again.
    assert inbox.stored == [("telegram", "a")]
    assert len(waits) == 1


async def test_failures_wait_longer_each_time_up_to_a_limit() -> None:
    waits = await run(FakeClient(*[SendError("no answer")] * 10), FakeInbox())
    assert waits[:3] == [2, 4, 8] and waits[-1] == MAX_BACKOFF


async def test_a_success_resets_the_waiting_time() -> None:
    error = SendError("no answer")
    assert await run(FakeClient(error, error, [], error), FakeInbox()) == [2, 4, 2]


@pytest.mark.parametrize("code", [401, 404])
async def test_a_rejected_token_stops_polling(code: int, caplog) -> None:
    client = FakeClient(SendError("Unauthorized", code=code))
    await poll_forever(client, FakeInbox())
    assert "telegram_token_rejected" in caplog.messages
