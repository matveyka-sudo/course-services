from typing import Any
from uuid import UUID

from src.core.database import Connection


class OutboxRepository:
    def __init__(self, connection: Connection):
        self.connection = connection

    async def add(self, submission_id: UUID, payload: dict[str, Any]) -> None:
        await self.connection.execute(
            "INSERT INTO outbox_events (submission_id, payload) VALUES ($1, $2)",
            submission_id,
            payload,
        )

    async def due(self, limit: int) -> list[UUID]:
        rows = await self.connection.fetch(
            """
            SELECT submission_id FROM outbox_events
            WHERE processed_at IS NULL AND available_at <= clock_timestamp()
            ORDER BY available_at, submission_id LIMIT $1
            """,
            limit,
        )
        return [row["submission_id"] for row in rows]

    async def claim(
        self, submission_id: UUID | None, lease: float
    ) -> dict[str, Any] | None:
        row = await self.connection.fetchrow(
            """
            UPDATE outbox_events
            SET deliveries = deliveries + 1,
                available_at = clock_timestamp() + $2 * interval '1 second'
            WHERE submission_id = (
                SELECT submission_id FROM outbox_events
                WHERE processed_at IS NULL AND available_at <= clock_timestamp()
                AND ($1::uuid IS NULL OR submission_id = $1)
                ORDER BY available_at, submission_id LIMIT 1 FOR UPDATE SKIP LOCKED
            )
            RETURNING submission_id, payload, deliveries
            """,
            submission_id,
            lease,
        )
        return dict(row) if row else None

    async def finish(
        self, submission_id: UUID, delivery: int, done: bool, delay: float
    ) -> bool:
        return bool(
            await self.connection.fetchval(
                """
            UPDATE outbox_events
            SET attempts = attempts + 1,
                processed_at = CASE WHEN $3 THEN clock_timestamp() ELSE NULL END,
                available_at = clock_timestamp() + $4 * interval '1 second'
            WHERE submission_id = $1 AND deliveries = $2 AND processed_at IS NULL
            RETURNING true
            """,
                submission_id,
                delivery,
                done,
                delay,
            )
        )

    async def release(self, submission_id: UUID, delivery: int) -> None:
        await self.connection.execute(
            """
            UPDATE outbox_events SET available_at = clock_timestamp()
            WHERE submission_id = $1 AND deliveries = $2 AND processed_at IS NULL
            """,
            submission_id,
            delivery,
        )
