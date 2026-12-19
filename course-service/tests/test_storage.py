import asyncio
import os
import shutil
import subprocess
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import text

from src.core.config import ROOT, DatabaseSettings, Settings
from src.infrastructure.orm.database import database_namespace
from src.web.app import create_app
from tests import test_api
from tests.conftest import SECRET, auth
from tests.test_api import BASE, headers
from tests.test_webhooks import PATH, signed


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    path = tmp_path_factory.mktemp("sqlite") / "data" / "test.sqlite3"
    env = dict(os.environ, DATABASE__ENGINE="SQLite", DATABASE__SQLITE_PATH=str(path))
    for args in (
        ("upgrade", "head"),
        ("check",),
        ("downgrade", "base"),
        ("upgrade", "head"),
    ):
        subprocess.run(
            [ROOT / ".venv/bin/alembic", *args], env=env, cwd=ROOT, check=True
        )
    return path


@pytest.fixture
async def app(template, tmp_path):
    path = tmp_path / "test.sqlite3"
    shutil.copyfile(template, path)
    settings = Settings(
        _env_file=None,
        auth={"secret": SECRET},
        database={
            "engine": "SQLite",
            "backend": "asyncpg",
            "sqlite_path": path,
            "dsn": "postgresql://localhost:1/unreachable",
        },
        checker={"url": None, "webhook_secret": "test-webhook-key"},
        redis={"url": ""},
        max_upload_bytes=1024,
    )
    application = create_app(settings)
    async with application.router.lifespan_context(application):
        yield application


def test_engine_selection(tmp_path):
    assert DatabaseSettings().engine == "postgresql"
    assert DatabaseSettings(engine="PostgreSQL").engine == "postgresql"
    with pytest.raises(ValidationError, match="sqlite"):
        DatabaseSettings(engine="mysql")
    with pytest.raises(ValidationError, match="AUTH__SECRET"):
        Settings(_env_file=None, auth={"secret": "short"})
    settings = DatabaseSettings(sqlite_path=tmp_path / "db.sqlite")
    first = database_namespace(settings)
    settings.engine = "sqlite"
    assert first != database_namespace(settings)
    settings.engine = "postgresql"
    assert first == database_namespace(settings)


@pytest.mark.parametrize(
    "scenario",
    [
        test_api.test_course_crud,
        test_api.test_fixed_page_sizes_and_sorting,
    ],
)
async def test_sqlite_courses(client, scenario):
    await scenario(client)


@pytest.mark.parametrize(
    "scenario",
    [
        test_api.test_student_filtering,
        test_api.test_assignment_crud,
        test_api.test_review_crud,
        test_api.test_artifacts,
        test_api.test_concurrent_attempt_limit,
        test_api.test_concurrent_idempotency,
        test_api.test_review_concurrency,
    ],
)
async def test_sqlite_api(client, resources, scenario):
    await scenario(client, resources)


async def test_sqlite_defaults_and_cascade(app):
    async with app.state.uow_factory() as uow:
        course = await uow.courses.create({"professor_id": 1, "title": "Test"})
        assert course["student_ids"] == []
        assert course["created_at"].utcoffset().total_seconds() == 0
        task = await uow.assignments.create(
            {"title": "Test", "course_id": course["id"]}
        )
        await uow.courses.delete(course["id"])
    async with app.state.uow_factory(readonly=True) as uow:
        assert await uow.assignments.get(task["id"]) is None
        assert await uow.courses.session.scalar(text("PRAGMA foreign_keys")) == 1


async def test_last_attempt_across_apps(app, client, resources):
    body = {"assignment_id": resources["assignment"]["id"], "solution": "last"}

    async def submit(session):
        return await session.post(
            f"{BASE}/submissions", json=body, headers=headers("student", 10)
        )

    for _ in range(8):
        assert (await submit(client)).status_code == 201
    other = create_app(app.state.settings)
    async with other.router.lifespan_context(other):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=other), base_url="http://test"
        ) as second:
            results = await asyncio.gather(submit(client), submit(second))
    assert sorted(result.status_code for result in results) == [201, 422]


async def test_sqlite_webhook_and_lease(app, client, resources):
    submission_id = UUID(resources["submission"]["id"])
    factory = app.state.uow_factory
    async with factory() as work:
        first = await work.outbox.claim(submission_id, 0)
    async with factory() as work:
        second = await work.outbox.claim(submission_id, 60)
        assert not await work.outbox.finish(submission_id, first["deliveries"], True, 0)
        assert await work.outbox.claim(submission_id, 60) is None
    event = {
        "event_id": str(uuid4()),
        "event": "submission.completed",
        "submission_id": str(submission_id),
    }
    results = await asyncio.gather(
        *(client.post(PATH, **signed(event)) for _ in range(6))
    )
    assert all(r.status_code == 204 for r in results)
    async with factory() as work:
        assert await work.outbox.finish(submission_id, second["deliveries"], True, 0)
    response = await client.get(
        f"{BASE}/submissions/{submission_id}", headers=auth("student", 10)
    )
    assert response.json()["status"] == "COMPLETED"


async def test_sqlite_readonly(app):
    from sqlalchemy.exc import OperationalError

    with pytest.raises(OperationalError, match="readonly"):
        async with app.state.uow_factory(readonly=True) as work:
            await work.courses.create({"professor_id": 1, "title": "Blocked"})
    async with app.state.uow_factory() as work:
        course = await work.courses.create({"professor_id": 1, "title": "Allowed"})
        assert course["title"] == "Allowed"
