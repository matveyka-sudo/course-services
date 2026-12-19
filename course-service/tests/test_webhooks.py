import asyncio
import hmac
import json
import time
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from tests.test_outbox import worker

PATH = "/webhooks/checker"
SECRET = "test-webhook-key"


@pytest.fixture
def event(app, resources):
    app.state.settings.checker.webhook_secret = SecretStr(SECRET)
    return {
        "event_id": str(uuid4()),
        "event": "submission.completed",
        "submission_id": resources["submission"]["id"],
    }


def signed(event, offset=0):
    body = json.dumps(event, indent=2).encode()
    timestamp = str(int(time.time()) + offset)
    signature = hmac.digest(SECRET.encode(), timestamp.encode() + b"." + body, "sha256")
    return {
        "content": body,
        "headers": {
            "Content-Type": "application/json",
            "X-Webhook-Timestamp": timestamp,
            "X-Webhook-Signature": signature.hex(),
        },
    }


async def test_authentication(client, event, connection):
    for offset in (-3600, 3600):
        response = await client.post(PATH, **signed(event, offset))
        assert response.status_code == 401
    for header in ("X-Webhook-Signature", "X-Webhook-Timestamp"):
        request = signed(event)
        del request["headers"][header]
        assert (await client.post(PATH, **request)).status_code == 401
    request = signed(event)
    request["headers"]["X-Webhook-Signature"] = "0" * 64
    assert (await client.post(PATH, **request)).status_code == 401
    request = signed(event, -10)
    request["headers"]["X-Webhook-Timestamp"] = str(int(time.time()))
    assert (await client.post(PATH, **request)).status_code == 401
    request = signed(event)
    request["content"] += b" "
    assert (await client.post(PATH, **request)).status_code == 401
    assert await connection.fetchval("SELECT status FROM submissions") == "SUBMITTED"


async def test_disabled_and_invalid_event(app, client, event):
    invalid = {**event, "event": "submission.deleted"}
    assert (await client.post(PATH, **signed(invalid))).status_code == 422
    missing = {**event, "submission_id": str(uuid4())}
    assert (await client.post(PATH, **signed(missing))).status_code == 404
    assert (await client.post(PATH, **signed(event))).status_code == 204
    assert (await client.post(PATH, **signed(missing))).status_code == 409
    app.state.settings.checker.webhook_secret = SecretStr("")
    assert (await client.post(PATH, **signed(event))).status_code == 503


async def test_concurrent_delivery(app, client, connection, event, monkeypatch):
    async with app.state.uow_factory() as uow:
        repository = type(uow.submissions)
    update = repository.update
    changes = []

    async def record(self, resource_id, values):
        changes.append(values)
        return await update(self, resource_id, values)

    monkeypatch.setattr(repository, "update", record)
    responses = await asyncio.gather(
        *(client.post(PATH, **signed(event)) for _ in range(8))
    )
    assert all(response.status_code == 204 for response in responses)
    assert (await client.post(PATH, **signed(event))).status_code == 204
    assert (
        await client.post(PATH, **signed({**event, "event_id": str(uuid4())}))
    ).status_code == 204
    assert changes == [{"status": "COMPLETED"}]
    assert await connection.fetchval("SELECT status FROM submissions") == "COMPLETED"
    assert (
        await connection.fetchval(
            "SELECT count(*) FROM idempotency_keys WHERE operation = 'webhook:checker' AND key = $1",
            event["event_id"],
        )
        == 1
    )


async def test_failed_delivery_rolls_back(app, client, event, connection, monkeypatch):
    async with app.state.uow_factory() as uow:
        repository = type(uow.idempotency)
    save = repository.save

    async def fail(*args, **kwargs):
        await save(*args, **kwargs)
        raise RuntimeError("Storage failure")

    with monkeypatch.context() as patch:
        patch.setattr(repository, "save", fail)
        assert (await client.post(PATH, **signed(event))).status_code == 500
    assert await connection.fetchval("SELECT status FROM submissions") == "SUBMITTED"
    assert not await connection.fetchval(
        "SELECT count(*) FROM idempotency_keys WHERE key = $1", event["event_id"]
    )
    assert (await client.post(PATH, **signed(event))).status_code == 204
    assert await connection.fetchval("SELECT status FROM submissions") == "COMPLETED"


async def test_webhook_during_failed_check(app, client, event, connection):
    started = asyncio.Event()
    release = asyncio.Event()

    async def respond(request):
        started.set()
        await release.wait()
        return httpx.Response(503)

    async with worker(app, respond) as runner:
        check = asyncio.create_task(runner.process_once())
        try:
            await asyncio.wait_for(started.wait(), 2)
            delivery = asyncio.create_task(client.post(PATH, **signed(event)))
            await asyncio.sleep(0)
        finally:
            release.set()
            await check
        assert (await delivery).status_code == 204
        assert await runner.process_once()
        assert not await runner.process_once()
    assert await connection.fetchval("SELECT status FROM submissions") == "COMPLETED"
