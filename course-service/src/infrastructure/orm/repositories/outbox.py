from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import Select, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.infrastructure.orm.models import OutboxModel


class OutboxRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, submission_id: UUID, payload: dict[str, Any]) -> None:
        event = OutboxModel(submission_id=submission_id, payload=payload)
        self.session.add(event)
        await self.session.flush()

    @staticmethod
    def pending() -> Select[tuple[UUID]]:
        return (
            select(OutboxModel.submission_id)
            .where(
                OutboxModel.processed_at.is_(None),
                OutboxModel.available_at <= datetime.now(UTC),
            )
            .order_by(OutboxModel.available_at, OutboxModel.submission_id)
        )

    async def due(self, limit: int) -> list[UUID]:
        return list(await self.session.scalars(self.pending().limit(limit)))

    async def claim(
        self, submission_id: UUID | None, lease: float
    ) -> dict[str, Any] | None:
        pending = self.pending().limit(1)
        if submission_id is not None:
            pending = pending.where(OutboxModel.submission_id == submission_id)
        if self.session.get_bind().dialect.name == "postgresql":
            pending = pending.with_for_update(skip_locked=True)
        query = (
            update(OutboxModel)
            .where(OutboxModel.submission_id == pending.scalar_subquery())
            .values(
                deliveries=OutboxModel.deliveries + 1,
                available_at=datetime.now(UTC) + timedelta(seconds=lease),
            )
            .returning(
                OutboxModel.submission_id, OutboxModel.payload, OutboxModel.deliveries
            )
        )
        row = (await self.session.execute(query)).mappings().first()
        return dict(row) if row else None

    async def finish(
        self, submission_id: UUID, delivery: int, done: bool, delay: float
    ) -> bool:
        now = datetime.now(UTC)
        query = (
            update(OutboxModel)
            .where(
                OutboxModel.submission_id == submission_id,
                OutboxModel.deliveries == delivery,
                OutboxModel.processed_at.is_(None),
            )
            .values(
                attempts=OutboxModel.attempts + 1,
                processed_at=now if done else None,
                available_at=now + timedelta(seconds=delay),
            )
            .returning(OutboxModel.submission_id)
        )
        return await self.session.scalar(query) is not None

    async def release(self, submission_id: UUID, delivery: int) -> None:
        await self.session.execute(
            update(OutboxModel)
            .where(
                OutboxModel.submission_id == submission_id,
                OutboxModel.deliveries == delivery,
                OutboxModel.processed_at.is_(None),
            )
            .values(available_at=datetime.now(UTC))
        )
