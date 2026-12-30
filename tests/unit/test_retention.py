"""The hourly loop around the deletion."""

import asyncio

import pytest

from app.services import retention

pytestmark = [pytest.mark.unit, pytest.mark.anyio]


async def test_it_cleans_at_startup_and_every_hour_also_after_an_error(monkeypatch, caplog) -> None:
    results, waits = [3, ConnectionError("secret-host"), 0], []

    async def delete(sessions):
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    async def sleep(seconds):
        waits.append(seconds)
        if not results:
            raise asyncio.CancelledError

    monkeypatch.setattr(retention, "delete_old_messages", delete)
    with pytest.raises(asyncio.CancelledError):
        await retention.delete_forever(None, sleep=sleep)
    assert waits == [3_600, 3_600, 3_600]
    assert "secret-host" not in caplog.text
