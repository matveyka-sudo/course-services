from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.infrastructure.orm.models import OutboxModel


class OutboxRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, submission_id: UUID, payload: dict[str, Any]) -> None:
        event = OutboxModel(submission_id=submission_id, payload=payload)
        self.session.add(event)
        await self.session.flush()

    async def claim(self, submission_id: UUID | None = None) -> dict[str, Any] | None:
        query = (
            select(OutboxModel.submission_id, OutboxModel.payload)
            .where(
                OutboxModel.processed_at.is_(None),
                OutboxModel.available_at <= func.clock_timestamp(),
            )
            .order_by(OutboxModel.available_at, OutboxModel.submission_id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if submission_id is not None:
            query = query.where(OutboxModel.submission_id == submission_id)
        row = (await self.session.execute(query)).mappings().first()
        return dict(row) if row else None

    async def finish(
        self, submission_id: UUID, success: bool, retry_delay: float
    ) -> None:
        query = (
            update(OutboxModel)
            .where(OutboxModel.submission_id == submission_id)
            .values(
                attempts=OutboxModel.attempts + 1,
                processed_at=func.clock_timestamp() if success else None,
                available_at=func.clock_timestamp() + timedelta(seconds=retry_delay),
            )
        )
        await self.session.execute(query)
