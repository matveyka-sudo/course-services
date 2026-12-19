import asyncio
from uuid import UUID

import asyncpg
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from src.infrastructure import unit_of_work
from src.infrastructure.orm import unit_of_work as orm_unit_of_work
from src.web.schemas.courses import Course
from src.web.schemas.users import User
from src.web.services.base import BaseService


@pytest.mark.parametrize(
    "readonly,isolation,read_only",
    [(False, "read committed", "off"), (True, "repeatable read", "on")],
)
async def test_transaction_mode_and_shared_connection(
    app, backend, readonly, isolation, read_only
):
    factory = app.state.uow_factory
    work = factory(readonly=readonly)
    assert work is not factory(readonly=readonly)

    async with work as uow:
        assert uow is work
        repositories = (
            uow.assignments,
            uow.submissions,
            uow.reviews,
            uow.artifacts,
            uow.outbox,
            uow.idempotency,
        )
        if backend == "orm":
            session = uow.courses.session
            assert all(repository.session is session for repository in repositories)
            assert await session.scalar(text("SHOW transaction_isolation")) == isolation
            assert await session.scalar(text("SHOW transaction_read_only")) == read_only
            return
        connection = uow.courses.connection
        assert all(repository.connection is connection for repository in repositories)
        assert await connection.fetchval("SHOW transaction_isolation") == isolation
        assert await connection.fetchval("SHOW transaction_read_only") == read_only


@pytest.mark.parametrize("error", [RuntimeError, asyncio.CancelledError])
async def test_failed_enter_releases_connection(app, backend, monkeypatch, error):
    work = app.state.uow_factory()

    def fail(connection):
        if backend == "orm":
            assert connection.in_transaction()
        else:
            assert connection.is_in_transaction()
        raise error("Adapter initialization failed")

    with monkeypatch.context() as patch:
        if backend == "orm":
            patch.setattr(orm_unit_of_work, "ReviewRepository", fail)
        else:
            patch.setattr(unit_of_work, "ReviewAdapter", fail)
        with pytest.raises(error, match="Adapter initialization failed"):
            async with work:
                pytest.fail("The Unit of Work opened with an incomplete repository set")

    if backend == "orm":
        assert app.state.database.engine.pool.checkedout() == 0
        async with work as uow:
            assert uow.reviews.session.in_transaction()
        return
    pool = app.state.database.pool
    assert pool.get_idle_size() == pool.get_size()
    async with work as uow:
        assert uow.reviews.connection.is_in_transaction()


async def test_create_once_uses_supplied_unit_of_work(app):
    factory = app.state.uow_factory
    service = BaseService(factory)
    user = User(id=0, role="admin")
    values = {"title": "Python", "professor_id": 1}

    async def save(uow):
        return Course.model_validate(await uow.courses.create(values))

    with pytest.raises(RuntimeError, match="Rollback"):
        async with factory() as uow:
            course, created = await service.create_once(
                user, "create_course", "test-key", values, Course, action=save, uow=uow
            )
            assert created
            assert await uow.courses.get(course.id) is not None
            assert await uow.idempotency.get(user.id, "create_course", "test-key")
            raise RuntimeError("Rollback")

    async with factory(readonly=True) as uow:
        assert await uow.courses.get(course.id) is None
        assert await uow.idempotency.get(user.id, "create_course", "test-key") is None


async def test_readonly_rejects_writes(app, backend):
    factory = app.state.uow_factory
    error = DBAPIError if backend == "orm" else asyncpg.ReadOnlySQLTransactionError
    with pytest.raises(error) as failure:
        async with factory(readonly=True) as uow:
            await uow.courses.create({"title": "Blocked", "professor_id": 1})
    cause = failure.value.orig if backend == "orm" else failure.value
    assert cause.sqlstate == "25006"
    async with factory() as uow:
        assert await uow.courses.page(0, 12) == ([], 0)
        await uow.courses.create({"title": "Allowed", "professor_id": 1})


async def test_failed_commit_rolls_back_and_releases_connection(app, backend):
    factory = app.state.uow_factory
    error = IntegrityError if backend == "orm" else asyncpg.UniqueViolationError
    with pytest.raises(error) as failure:
        async with factory() as uow:
            course = await uow.courses.create({"title": "Rollback", "professor_id": 1})
            statements = [
                "CREATE TEMP TABLE deferred_test (id int UNIQUE DEFERRABLE INITIALLY DEFERRED) ON COMMIT DROP",
                "INSERT INTO deferred_test VALUES (1), (1)",
            ]
            for statement in statements:
                if backend == "orm":
                    await uow.courses.session.execute(text(statement))
                else:
                    await uow.courses.connection.execute(statement)
            assert await uow.courses.get(course["id"]) == course
    cause = failure.value.orig if backend == "orm" else failure.value
    assert cause.sqlstate == "23505"
    if backend == "orm":
        assert app.state.database.engine.pool.checkedout() == 0
    else:
        pool = app.state.database.pool
        assert pool.get_idle_size() == pool.get_size()
    async with factory() as uow:
        assert await uow.courses.get(course["id"]) is None
        await uow.courses.create({"title": "Committed", "professor_id": 1})


async def test_defaults_updates_and_cascade(app, connection):
    async with app.state.uow_factory() as uow:
        course = await uow.courses.create({"title": "SQL", "professor_id": 1})
        assert course["status"] == "DRAFT"
        assert course["student_ids"] == []
        assert course["description"] == ""
        assert course["created_at"] == course["updated_at"]
        assert await uow.courses.update(course["id"], {}) == course
        changed = await uow.courses.update(course["id"], {"title": "SQL"})
        assert changed["updated_at"] > course["updated_at"]
        task = await uow.assignments.create({"title": "A", "course_id": course["id"]})
        result = await uow.submissions.create(
            {
                "assignment_id": task["id"],
                "student_id": 10,
                "attempt": 1,
                "solution": "1",
            }
        )
        await uow.reviews.create(
            {"submission_id": result["id"], "grade": 90, "professor_id": 1}
        )
        await uow.artifacts.create(
            {
                "submission_id": result["id"],
                "filename": "file",
                "content_type": "text/plain",
                "size": 1,
                "sha256": "0" * 64,
                "content": b"x",
            }
        )
        await uow.outbox.add(result["id"], {"test": True})
    async with app.state.uow_factory() as uow:
        await uow.courses.delete(course["id"])
    for table in (
        "courses",
        "assignments",
        "submissions",
        "reviews",
        "artifacts",
        "outbox_events",
    ):
        assert await connection.fetchval(f"SELECT count(*) FROM {table}") == 0


async def test_invalid_grade_is_not_a_review_conflict(app, resources, backend):
    error = IntegrityError if backend == "orm" else asyncpg.CheckViolationError
    with pytest.raises(error) as failure:
        async with app.state.uow_factory() as uow:
            await uow.reviews.create(
                {
                    "submission_id": UUID(resources["submission"]["id"]),
                    "professor_id": 1,
                    "grade": 101,
                }
            )
    cause = failure.value.orig if backend == "orm" else failure.value
    assert cause.sqlstate == "23514"
