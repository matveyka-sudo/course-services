import asyncio
from statistics import median
from time import perf_counter
from uuid import UUID, uuid4

import pytest
from redis.asyncio import Redis
from sqlalchemy import event

from src.core.config import RedisSettings, Settings
from src.infrastructure.redis_store import RedisStore
from src.web.app import create_app
from src.web.schemas.users import User
from tests.conftest import auth
from tests.test_api import BASE, headers


async def test_broker_without_cache(database_dsn, redis_url):
    settings = Settings(
        _env_file=None,
        database={"dsn": database_dsn},
        redis={"url": ""},
        queue={"url": redis_url, "name": uuid4().hex},
        checker={"url": "http://checker:8001/check"},
    )
    application = create_app(settings)
    async with application.router.lifespan_context(application):
        assert application.state.store is None
        queue = application.state.queue
        submission_id = uuid4()
        assert await queue.publish(submission_id)
        async with Redis.from_url(redis_url) as broker:
            message = await broker.rpop(queue.broker.queue_name)
            assert str(submission_id).encode() in message


@pytest.fixture
async def store(app, redis_url):
    config = app.state.settings.model_copy(deep=True)
    config.redis = RedisSettings(url=redis_url, submission_limit=2, window=2)
    redis = RedisStore(config)
    app.state.store = redis
    try:
        yield redis
    finally:
        await redis.client.aclose()


async def test_cached_permissions_and_invalidation(client, resources, store):
    course_id = UUID(resources["course"]["id"])
    path = f"{BASE}/courses/{course_id}"
    student = auth("student", 10)
    assert (await client.get(path, headers=student)).status_code == 200
    assert (await client.get(path)).status_code == 401
    for role, uid in [("student", 20), ("professor", 2)]:
        assert (await client.get(path, headers=auth(role, uid))).status_code == 404
        page = await client.get(f"{BASE}/courses", headers=auth(role, uid))
        assert page.json()["pagination"]["total"] == 0
    key = store.course_key(course_id)
    assert 0 < await store.client.ttl(key) <= store.config.ttl
    user = User(id=10, role="student")
    version, old = await store.read(course_id, user)
    assert old.title == "Python"
    response = await client.patch(
        path, headers=auth("professor", 1), json={"title": "New"}
    )
    assert response.status_code == 200
    await store.write(version, old, user)
    assert not await store.client.exists(key)
    assert (await client.get(path, headers=student)).json()["title"] == "New"
    assert (await client.delete(path, headers=auth())).status_code == 204
    assert (await client.get(path, headers=student)).status_code == 404


async def test_limiter_without_cache(client, resources, store, backend):
    user_id = 10 if backend == "orm" else 11
    store.config.cache_enabled = False
    body = {"assignment_id": resources["assignment"]["id"], "solution": "answer"}

    async def send():
        return await client.post(
            f"{BASE}/submissions", json=body, headers=headers("student", user_id)
        )

    results = await asyncio.gather(*(send() for _ in range(6)))
    assert sorted(r.status_code for r in results) == [201, 201, 429, 429, 429, 429]
    error = next(r for r in results if r.status_code == 429)
    assert 1 <= int(error.headers["Retry-After"]) <= store.config.window
    assert error.json()["error"]["code"] == "RATE_LIMITED"
    assert error.headers["content-type"] == "application/problem+json"


async def test_unavailable_redis(app, client, resources):
    config = app.state.settings.model_copy(deep=True)
    config.redis = RedisSettings(url="redis://127.0.0.1:1", timeout=0.1)
    redis = RedisStore(config)
    app.state.store = redis
    try:
        response = await client.get(
            f"{BASE}/courses/{resources['course']['id']}", headers=auth()
        )
        assert response.status_code == 200
        await redis.limit_submission(10)
    finally:
        await redis.client.aclose()


async def test_cache_load(database_dsn, connection, redis_url):
    import httpx

    from tests.conftest import SECRET

    config = Settings(
        _env_file=None,
        database={"engine": "postgresql", "dsn": database_dsn, "backend": "orm"},
        auth={"secret": SECRET},
        redis={"url": redis_url},
    )
    app = create_app(config)
    queries = []

    def count(_conn, _cursor, statement, *_args):
        if statement.startswith("SELECT"):
            queries.append(statement)

    async with app.router.lifespan_context(app):
        event.listen(
            app.state.database.engine.sync_engine, "before_cursor_execute", count
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                f"{BASE}/courses",
                json={"title": uuid4().hex, "professor_id": 1},
                headers=headers(),
            )
            path = f"{BASE}/courses/{response.json()['id']}"
            credentials = auth()
            for enabled in (False, True):
                config.redis.cache_enabled = enabled
                queries.clear()
                times = []
                for _ in range(100):
                    start = perf_counter()
                    result = await client.get(path, headers=credentials)
                    times.append((perf_counter() - start) * 1000)
                    assert result.json() == response.json()
                print(
                    f"cache={enabled} n=100 SELECT={len(queries)} median={median(times):.2f}ms p95={sorted(times)[94]:.2f}ms"
                )
                assert len(queries) == (1 if enabled else 100)


async def test_cache_expires(client, resources, store):
    store.config.ttl = 1
    course_id = UUID(resources["course"]["id"])
    path = f"{BASE}/courses/{course_id}"
    assert (await client.get(path, headers=auth())).status_code == 200
    assert await store.client.exists(store.course_key(course_id))
    await asyncio.sleep(1.05)
    assert not await store.client.exists(store.course_key(course_id))


async def test_concurrent_fill(client, resources, store, monkeypatch):
    path = f"{BASE}/courses/{resources['course']['id']}"
    write = store.write

    async def delayed_write(version, course, user):
        changed = await client.patch(
            path, headers=auth("professor", 1), json={"title": "Updated"}
        )
        assert changed.status_code == 200
        return await write(version, course, user)

    monkeypatch.setattr(store, "write", delayed_write)
    assert (await client.get(path, headers=auth())).json()["title"] == "Updated"
