from typing import Any

from sqlalchemy import select

from src.infrastructure.orm.models import CourseModel
from src.infrastructure.orm.repositories.base import Repository


class CourseRepository(Repository[CourseModel]):
    model = CourseModel

    async def page(self, offset: int, limit: int) -> tuple[list[dict[str, Any]], int]:
        query = select(CourseModel).order_by(
            CourseModel.created_at.desc(), CourseModel.id
        )
        return await self.paginate(query, offset, limit)
