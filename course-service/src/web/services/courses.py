from uuid import UUID

from src.application.ports import UnitOfWorkPort
from src.web.schemas.base import Page
from src.web.schemas.courses import Course, CourseCreate, CourseQuery, CourseUpdate
from src.web.schemas.users import Role, User
from src.web.services.base import BaseService


class CourseService(BaseService):
    async def create(self, data: CourseCreate, user: User, key: str) -> Course:
        self.require_role(user, Role.ADMIN)

        async def save(uow: UnitOfWorkPort) -> Course:
            values = data.model_dump()
            values["student_ids"] = sorted(set(values["student_ids"]))
            return Course.model_validate(await uow.courses.create(values))

        result, _ = await self.create_once(
            user,
            "create_course",
            key,
            data.model_dump(mode="json"),
            Course,
            action=save,
        )
        return result

    async def list(self, query: CourseQuery) -> Page[Course]:
        async with self.uow(readonly=True) as uow:
            rows, total = await uow.courses.page(query.offset, query.limit)
            return self.page(Course, rows, total, query.offset, query.limit)

    async def get(self, resource_id: UUID) -> Course:
        async with self.uow(readonly=True) as uow:
            return Course.model_validate(await self.course(uow, resource_id))

    async def update(self, resource_id: UUID, data: CourseUpdate, user: User) -> Course:
        self.require_role(user, Role.PROFESSOR)
        async with self.uow() as uow:
            course = await self.course(uow, resource_id, lock=True)
            self.require_professor(user, course)
            updated = await uow.courses.update(
                resource_id, data.model_dump(exclude_unset=True)
            )
            return Course.model_validate(updated)

    async def delete(self, resource_id: UUID, user: User) -> None:
        self.require_role(user, Role.ADMIN)
        async with self.uow() as uow:
            await self.course(uow, resource_id, lock=True)
            await uow.courses.delete(resource_id)
