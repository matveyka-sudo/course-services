import asyncio
import json
import os
import re
import subprocess
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import asyncpg
import httpx
import jwt
import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012
from sqlalchemy import make_url
from testcontainers.community.postgres import PostgresContainer
from testcontainers.community.redis import RedisContainer

from src.core.config import ROOT, Settings
from src.web.app import create_app

SECRET = "test-secret-with-at-least-thirty-two-characters"


def auth(role="admin", user_id=0, **claims):
    payload = {
        "sub": str(user_id),
        "role": role,
        "exp": datetime.now(UTC) + timedelta(hours=1),
        **claims,
    }
    return {"Authorization": f"Bearer {jwt.encode(payload, SECRET, algorithm='HS256')}"}


@pytest.fixture(scope="session")
def admin_dsn():
    if dsn := os.environ.get("TEST_DATABASE_DSN"):
        yield dsn
    else:
        with PostgresContainer("postgres:17-alpine", driver=None) as postgres:
            yield postgres.get_connection_url()


@pytest.fixture(scope="session")
def redis_url():
    if url := os.environ.get("TEST_REDIS_URL"):
        yield url
    else:
        with RedisContainer("redis:7-alpine") as redis:
            yield f"redis://{redis.get_container_host_ip()}:{redis.get_exposed_port(6379)}/0"


@pytest.fixture(scope="session")
def database_dsn(admin_dsn):
    name = f"course_service_test_{uuid4().hex}"
    dsn = make_url(admin_dsn).set(database=name).render_as_string(hide_password=False)

    async def create():
        connection = await asyncpg.connect(admin_dsn)
        try:
            await connection.execute(f'CREATE DATABASE "{name}"')
        finally:
            await connection.close()

    async def drop():
        connection = await asyncpg.connect(admin_dsn)
        try:
            await connection.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
        finally:
            await connection.close()

    asyncio.run(create())
    try:
        environment = {
            **os.environ,
            "DATABASE__ENGINE": "postgresql",
            "DATABASE__DSN": dsn,
        }

        def migrate(*args):
            subprocess.run(
                [str(ROOT / ".venv/bin/alembic"), *args],
                cwd=ROOT,
                env=environment,
                check=True,
            )

        migrate("upgrade", "0001")
        migrate("upgrade", "head")
        migrate("check")
        yield dsn
        migrate("downgrade", "0001")
        migrate("upgrade", "head")
        migrate("downgrade", "base")
        migrate("upgrade", "head")
        migrate("check")
    finally:
        asyncio.run(drop())


@pytest.fixture(params=["asyncpg", "orm"])
def backend(request):
    return request.param


@pytest.fixture
async def connection(database_dsn):
    connection = await asyncpg.connect(database_dsn)
    try:
        await connection.set_type_codec(
            "jsonb", schema="pg_catalog", encoder=json.dumps, decoder=json.loads
        )
        await connection.execute(
            "TRUNCATE courses, assignments, submissions, reviews, artifacts, idempotency_keys CASCADE"
        )
        yield connection
    finally:
        await connection.close()


@pytest.fixture
async def app(database_dsn, backend, connection):
    settings = Settings(
        _env_file=None,
        database={"engine": "postgresql", "dsn": database_dsn, "backend": backend},
        redis={"url": ""},
        auth={"secret": SECRET},
        checker={"url": None},
        max_upload_bytes=1024,
    )
    application = create_app(settings)
    async with application.router.lifespan_context(application):
        yield application


@pytest.fixture
async def client(app):
    contract = app.openapi()
    registry = Registry().with_resource(
        "urn:course:api", Resource(contract, DRAFT202012)
    )

    async def validate_response(response):
        await response.aread()
        for template, path_item in contract["paths"].items():
            pattern = re.sub(r"\{[^}]+\}", "[^/]+", template)
            if re.fullmatch(pattern, response.request.url.path):
                operation = path_item.get(response.request.method.lower(), {})
                description = operation.get("responses", {}).get(
                    str(response.status_code)
                )
                if description is None:
                    return
                if "$ref" in description:
                    description = (
                        registry.resolver("urn:course:api")
                        .lookup(description["$ref"])
                        .contents
                    )
                media = description.get("content", {}).get(
                    response.headers.get("Content-Type", "").split(";")[0]
                )
                if media:
                    validator = Draft202012Validator(
                        contract, registry=registry
                    ).evolve(schema=media["schema"])
                    validator.validate(response.json())
                return

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        event_hooks={"response": [validate_response]},
    ) as session:
        yield session


@pytest.fixture
async def resources(client):
    async def create(path, body, role, user_id):
        response = await client.post(
            path,
            json=body,
            headers={**auth(role, user_id), "Idempotency-Key": uuid4().hex},
        )
        assert response.status_code == 201, response.text
        return response.json()

    course = await create(
        "/api/v1/courses",
        {"title": "Python", "professor_id": 1, "student_ids": [10, 11]},
        "admin",
        0,
    )
    assignment = await create(
        "/api/v1/assignments",
        {"title": "Async", "course_id": course["id"]},
        "professor",
        1,
    )
    submission = await create(
        "/api/v1/submissions",
        {"assignment_id": assignment["id"], "solution": "print(1)"},
        "student",
        10,
    )
    return {"course": course, "assignment": assignment, "submission": submission}
