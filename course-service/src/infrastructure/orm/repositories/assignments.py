from typing import Any

from sqlalchemy import select

from src.infrastructure.orm.models import AssignmentModel
from src.infrastructure.orm.repositories.base import Repository
from src.web.schemas.users import User


class AssignmentRepository(Repository[AssignmentModel]):
    model = AssignmentModel

    async def page(
        self, user: User, offset: int, limit: int
    ) -> tuple[list[dict[str, Any]], int]:
        query = select(AssignmentModel).order_by(
            AssignmentModel.created_at, AssignmentModel.id
        )
        query = query.join(AssignmentModel.course)
        return await self.paginate(query.where(self.course_access(user)), offset, limit)
