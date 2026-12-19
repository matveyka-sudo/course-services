import asyncio
from uuid import UUID

import httpx

from tests.test_outbox import event_for, worker


async def test_bounded_retries(app, resources, connection):
    calls = []

    async def unavailable(request):
        calls.append(request)
        return httpx.Response(503)

    async with worker(app, unavailable) as runner:
        for _ in range(runner.settings.max_deliveries):
            assert await runner.process_once()
        assert not await runner.process_once()
        assert len(calls) == runner.settings.max_deliveries
    event = await event_for(connection, resources["submission"]["id"])
    assert event["processed_at"] is not None
    assert await connection.fetchval("SELECT status FROM submissions") == "FAILED"


async def test_expired_delivery_cannot_overwrite(app, resources, connection):
    started = asyncio.Event()
    release = asyncio.Event()

    async def slow(request):
        started.set()
        await release.wait()
        return httpx.Response(503)

    async def success(request):
        return httpx.Response(200, json={"status": "COMPLETED"})

    async with worker(app, slow) as first, worker(app, success) as second:
        task = asyncio.create_task(first.process_once())
        try:
            await asyncio.wait_for(started.wait(), 2)
            async with asyncio.timeout(2):
                await connection.execute("UPDATE outbox_events SET available_at=now()")
                assert await second.process_once()
        finally:
            release.set()
            await task
        assert not await first.process_once()
    event = await event_for(connection, UUID(resources["submission"]["id"]))
    assert event["deliveries"] == 2
    assert event["attempts"] == 1
    assert await connection.fetchval("SELECT status FROM submissions") == "COMPLETED"
