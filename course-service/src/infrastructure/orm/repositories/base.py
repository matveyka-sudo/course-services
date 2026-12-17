from typing import Any
from uuid import UUID

from sqlalchemy import Select, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.functions import count

from src.infrastructure.orm.models import (
    ArtifactModel,
    AssignmentModel,
    CourseModel,
    ReviewModel,
    SubmissionModel,
)

type Entity = (
    CourseModel | AssignmentModel | SubmissionModel | ReviewModel | ArtifactModel
)


class Repository[T: Entity]:
    model: type[T]

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def validate(self, values: dict[str, Any]) -> None:
        columns = set(self.model.__table__.columns.keys()) - {
            "id",
            "created_at",
            "updated_at",
        }
        if not values.keys() <= columns:
            raise ValueError("Unknown repository columns")

    @staticmethod
    def to_dict(obj: T) -> dict[str, Any]:
        return {
            column.key: getattr(obj, column.key) for column in obj.__table__.columns
        }

    async def get(
        self, resource_id: UUID, *, lock: bool = False
    ) -> dict[str, Any] | None:
        obj = await self.session.get(self.model, resource_id, with_for_update=lock)
        return self.to_dict(obj) if obj else None

    async def create(self, values: dict[str, Any]) -> dict[str, Any]:
        self.validate(values)
        obj = self.model(**values)
        self.session.add(obj)
        await self.session.flush()
        return self.to_dict(obj)

    async def update(
        self, resource_id: UUID, values: dict[str, Any]
    ) -> dict[str, Any] | None:
        self.validate(values)
        if not values:
            return await self.get(resource_id)
        query = (
            update(self.model)
            .where(self.model.id == resource_id)
            .values(**values, updated_at=func.clock_timestamp())
            .returning(self.model)
        )
        obj = await self.session.scalar(
            query, execution_options={"populate_existing": True}
        )
        return self.to_dict(obj) if obj else None

    async def delete(self, resource_id: UUID) -> None:
        obj = await self.session.get(self.model, resource_id)
        if obj:
            await self.session.delete(obj)
            await self.session.flush()

    async def paginate(
        self, query: Select[tuple[T]], offset: int, limit: int
    ) -> tuple[list[dict[str, Any]], int]:
        count_query = select(count()).select_from(query.order_by(None).subquery())
        total = (await self.session.execute(count_query)).scalar_one()
        rows = await self.session.scalars(query.offset(offset).limit(limit))
        return [self.to_dict(row) for row in rows], total
