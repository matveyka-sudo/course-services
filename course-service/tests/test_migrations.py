from sqlalchemy import CheckConstraint

from src.infrastructure.orm.models import Base


async def test_migrated_postgres_schema(connection):
    assert (
        await connection.fetchval("SELECT version_num FROM alembic_version") == "0003"
    )
    tables = await connection.fetch(
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename <> 'alembic_version'"
    )
    assert {row["tablename"] for row in tables} == set(Base.metadata.tables)
    assert len(tables) == 7

    for table in Base.metadata.tables.values():
        checks = [c for c in table.constraints if isinstance(c, CheckConstraint)]
        count = await connection.fetchval(
            "SELECT count(*) FROM pg_constraint WHERE conrelid = $1::text::regclass AND contype = 'c'",
            table.name,
        )
        assert count == len(checks), table.name

    indexes = await connection.fetch(
        "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public' AND indexname LIKE '%_idx'"
    )
    definitions = {row["indexname"]: row["indexdef"] for row in indexes}
    assert set(definitions) == {
        index.name for table in Base.metadata.tables.values() for index in table.indexes
    }
    assert "(created_at DESC, id)" in definitions["courses_created_idx"]
    assert "(created_at DESC, id)" in definitions["submissions_created_idx"]
    assert "(created_at, id)" in definitions["assignments_created_idx"]
    assert (
        "(available_at, submission_id) WHERE (processed_at IS NULL)"
        in definitions["outbox_pending_idx"]
    )
