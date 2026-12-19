from typing import Any
from uuid import UUID

from sqlalchemy import select

from src.infrastructure.orm.models import CourseModel
from src.infrastructure.orm.repositories.base import Repository
from src.web.schemas.users import User


class CourseRepository(Repository[CourseModel]):
    model = CourseModel

    async def can_read(self, resource_id: UUID, user: User) -> bool:
        query = select(CourseModel.id).where(
            CourseModel.id == resource_id, self.course_access(user)
        )
        return await self.session.scalar(query) is not None

    async def page(
        self, offset: int, limit: int, user: User | None = None
    ) -> tuple[list[dict[str, Any]], int]:
        query = select(CourseModel).order_by(
            CourseModel.created_at.desc(), CourseModel.id
        )
        if user:
            query = query.where(self.course_access(user))
        return await self.paginate(query, offset, limit)
