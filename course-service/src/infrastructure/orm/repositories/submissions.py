from typing import Any
from uuid import UUID

from sqlalchemy import false, select
from sqlalchemy.sql.functions import count

from src.infrastructure.orm.models import AssignmentModel, CourseModel, SubmissionModel
from src.infrastructure.orm.repositories.base import Repository
from src.web.schemas.users import Role, User


class SubmissionRepository(Repository[SubmissionModel]):
    model = SubmissionModel

    async def count_attempts(self, assignment_id: UUID, student_id: int) -> int:
        query = (
            select(count())
            .select_from(SubmissionModel)
            .where(
                SubmissionModel.assignment_id == assignment_id,
                SubmissionModel.student_id == student_id,
            )
        )
        return (await self.session.execute(query)).scalar_one()

    async def page(
        self, user: User, offset: int, limit: int
    ) -> tuple[list[dict[str, Any]], int]:
        query = select(SubmissionModel).order_by(
            SubmissionModel.created_at.desc(), SubmissionModel.id
        )
        if user.role == Role.STUDENT:
            query = query.where(SubmissionModel.student_id == user.id)
        elif user.role == Role.PROFESSOR:
            query = (
                query.join(SubmissionModel.assignment)
                .join(AssignmentModel.course)
                .where(CourseModel.professor_id == user.id)
            )
        else:
            query = query.where(false())
        return await self.paginate(query, offset, limit)
