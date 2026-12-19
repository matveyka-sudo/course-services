import asyncio
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from operator import attrgetter
from unittest.mock import AsyncMock

import httpx
import pytest

from src.core.config import CheckerSettings
from src.core.exceptions import CheckerError
from src.infrastructure.http_client import CircuitState, HttpClient, retry_after
from src.infrastructure.outbox_worker import OutboxWorker
from src.web.services.checker import CheckerService
from tests.test_outbox import event_for

URL = "https://checker.test/check"
status = attrgetter("status_code")


@pytest.mark.parametrize("code", [400, 404, 429, 500, 502, 503, 504])
async def test_retry_policy(code, monkeypatch):
    sleep = AsyncMock()
    monkeypatch.setattr(asyncio, "sleep", sleep)
    calls = []

    async def respond(request):
        calls.append(request)
        return httpx.Response(code)

    settings = CheckerSettings(max_attempts=3, backoff=0.1, jitter=0)
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        http = HttpClient(client, settings)
        with pytest.raises(CheckerError, match=str(code)):
            await http.request("GET", URL, status)
        if code in {400, 404}:
            assert len(calls) == 1
            assert http.circuit.failures == 0
            sleep.assert_not_awaited()
        else:
            assert len(calls) == 3
            assert [call.args[0] for call in sleep.await_args_list] == [0.1, 0.2]


async def test_retry_after_and_post_idempotency(monkeypatch):
    sleep = AsyncMock()
    monkeypatch.setattr(asyncio, "sleep", sleep)
    calls = []

    async def respond(request):
        calls.append(request)
        if len(calls) < 3:
            return httpx.Response(429, headers={"Retry-After": "2"})
        return httpx.Response(200)

    settings = CheckerSettings(max_attempts=3)
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        http = HttpClient(client, settings)
        with pytest.raises(CheckerError):
            await http.request("POST", URL, status)
        assert len(calls) == 1
        headers = {"Idempotency-Key": "example"}
        assert await http.request("POST", URL, status, headers=headers) == 200
        sleep.assert_awaited_once_with(2)
        assert calls[1].headers == calls[2].headers
    date = datetime.now(UTC) + timedelta(seconds=20)
    assert 18 < retry_after(format_datetime(date)) <= 20
    assert retry_after("invalid") == 0


async def test_breaker_recovery_and_single_probe(monkeypatch):
    now = 0
    monkeypatch.setattr("src.infrastructure.http_client.monotonic", lambda: now)
    started = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def respond(request):
        nonlocal calls
        calls += 1
        if calls < 4:
            raise httpx.ConnectError("unavailable")
        started.set()
        await release.wait()
        return httpx.Response(200)

    settings = CheckerSettings(failure_threshold=2, recovery_timeout=5)
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        http = HttpClient(client, settings)
        for _ in range(2):
            with pytest.raises(CheckerError):
                await http.request("GET", URL, status)
        assert http.circuit.state == CircuitState.OPEN
        with pytest.raises(CheckerError, match="Circuit open"):
            await http.request("GET", URL, status)
        assert calls == 2
        now += 5
        with pytest.raises(CheckerError):
            await http.request("GET", URL, status)
        assert calls == 3
        assert http.circuit.state == CircuitState.OPEN
        now += 5
        probe = asyncio.create_task(http.request("GET", URL, status))
        await asyncio.wait_for(started.wait(), 1)
        assert http.circuit.state == CircuitState.HALF_OPEN
        with pytest.raises(CheckerError, match="Circuit open"):
            await http.request("GET", URL, status)
        release.set()
        assert await probe == 200
        assert calls == 4
        assert http.circuit.state == CircuitState.CLOSED


async def test_queue_timeout_and_cancellation():
    started = asyncio.Event()

    async def respond(request):
        if not started.is_set():
            started.set()
            await asyncio.Event().wait()
        return httpx.Response(200)

    settings = CheckerSettings(concurrency=1, queue_timeout=0.02)
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        http = HttpClient(client, settings)
        first = asyncio.create_task(http.request("GET", URL, status))
        await asyncio.wait_for(started.wait(), 1)
        with pytest.raises(CheckerError, match="queue timeout"):
            await http.request("GET", URL, status)
        other = HttpClient(client, settings)
        assert await other.request("GET", URL, status) == 200
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        assert http.circuit.failures == 0
        assert await http.request("GET", URL, status) == 200


async def test_backoff_releases_slot(monkeypatch):
    waiting = asyncio.Event()
    resume = asyncio.Event()

    async def pause(delay):
        waiting.set()
        await resume.wait()

    async def respond(request):
        if not waiting.is_set():
            raise httpx.ReadError("reset")
        return httpx.Response(200)

    monkeypatch.setattr(asyncio, "sleep", pause)
    settings = CheckerSettings(concurrency=1, max_attempts=2)
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        http = HttpClient(client, settings)
        task = asyncio.create_task(http.request("GET", URL, status))
        await asyncio.wait_for(waiting.wait(), 1)
        assert await http.request("GET", URL, status) == 200
        resume.set()
        assert await task == 200


async def test_total_timeout():
    calls = 0

    async def respond(request):
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503)
        await asyncio.Event().wait()

    settings = CheckerSettings(timeout=0.1, max_attempts=3, backoff=0.01, jitter=0)
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        http = HttpClient(client, settings)
        with pytest.raises(CheckerError) as error:
            await asyncio.wait_for(http.request("GET", URL, status), 1)
        assert isinstance(error.value.__cause__, TimeoutError)
        assert calls == 2
        assert http.circuit.failures == 2


@pytest.mark.parametrize("code", [400, 429, 503])
async def test_worker_http_policy(app, connection, resources, code):
    requests = []

    async def respond(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(
                code, headers={"Retry-After": "60" if code == 429 else "0"}
            )
        return httpx.Response(200, json={"status": "COMPLETED"})

    factory = app.state.uow_factory
    settings = CheckerSettings(url=URL, max_attempts=3, backoff=0, jitter=0)
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        worker = OutboxWorker(factory, CheckerService(factory, client, settings))
        assert await worker.process_once()
        assert not await worker.process_once()
    event = await event_for(connection, resources["submission"]["id"])
    assert (event["processed_at"] is None) == (code == 429)
    if code == 429:
        assert (event["available_at"] - event["created_at"]).total_seconds() >= 60
    if code == 503:
        assert len(requests) == 2
        assert requests[0].content == requests[1].content
        assert (
            requests[0].headers["Idempotency-Key"]
            == requests[1].headers["Idempotency-Key"]
        )
    else:
        assert len(requests) == 1
    expected = "COMPLETED" if code == 503 else "FAILED"
    assert await connection.fetchval("SELECT status FROM submissions") == expected


async def test_late_success_does_not_close_open_circuit():
    started = asyncio.Event()
    release = asyncio.Event()

    async def respond(request):
        if started.is_set():
            return httpx.Response(503)
        started.set()
        await release.wait()
        return httpx.Response(200)

    settings = CheckerSettings(failure_threshold=1)
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        http = HttpClient(client, settings)
        slow = asyncio.create_task(http.request("GET", URL, status))
        await asyncio.wait_for(started.wait(), 1)
        with pytest.raises(CheckerError, match="503"):
            await http.request("GET", URL, status)
        release.set()
        assert await slow == 200
        assert http.circuit.state == CircuitState.OPEN
