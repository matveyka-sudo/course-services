from typing import Any

from sqlalchemy import any_, select

from src.infrastructure.orm.models import AssignmentModel, CourseModel
from src.infrastructure.orm.repositories.base import Repository
from src.web.schemas.users import Role, User


class AssignmentRepository(Repository[AssignmentModel]):
    model = AssignmentModel

    async def page(
        self, user: User, offset: int, limit: int
    ) -> tuple[list[dict[str, Any]], int]:
        query = select(AssignmentModel).order_by(
            AssignmentModel.created_at, AssignmentModel.id
        )
        if user.role == Role.STUDENT:
            query = query.join(AssignmentModel.course).where(
                any_(CourseModel.student_ids) == user.id
            )
        return await self.paginate(query, offset, limit)
