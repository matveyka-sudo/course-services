from uuid import UUID

from src.application.ports import UnitOfWorkFactoryPort, UnitOfWorkPort
from src.core.exceptions import not_found
from src.infrastructure.redis_store import RedisStore
from src.web.schemas.base import Page
from src.web.schemas.courses import Course, CourseCreate, CourseQuery, CourseUpdate
from src.web.schemas.users import Role, User
from src.web.services.base import BaseService


class CourseService(BaseService):
    def __init__(
        self, uow: UnitOfWorkFactoryPort, store: RedisStore | None = None
    ) -> None:
        super().__init__(uow)
        self.store = store

    async def create(self, data: CourseCreate, user: User, key: str) -> Course:
        self.require_role(user, Role.ADMIN)

        async def save(uow: UnitOfWorkPort) -> Course:
            values = data.model_dump()
            values["student_ids"] = sorted(set(values["student_ids"]))
            return Course.model_validate(await uow.courses.create(values))

        result, created = await self.create_once(
            user,
            "create_course",
            key,
            data.model_dump(mode="json"),
            Course,
            action=save,
        )
        if self.store and created:
            await self.store.invalidate(result.id)
        return result

    async def list(self, query: CourseQuery, user: User) -> Page[Course]:
        async with self.uow(readonly=True) as uow:
            rows, total = await uow.courses.page(query.offset, query.limit, user)
            return self.page(Course, rows, total, query.offset, query.limit)

    async def load(self, resource_id: UUID) -> Course:
        async with self.uow(readonly=True) as uow:
            return Course.model_validate(await self.course(uow, resource_id))

    async def get(self, resource_id: UUID, user: User) -> Course:
        if user.role != Role.ADMIN:
            async with self.uow(readonly=True) as uow:
                if not await uow.courses.can_read(resource_id, user):
                    raise not_found("COURSE")
        if not self.store:
            return await self.load(resource_id)
        version, cached = await self.store.read(resource_id, user)
        if cached is not None:
            return cached
        course = await self.load(resource_id)
        if version and await self.store.write(version, course, user) is False:
            return await self.load(resource_id)
        return course

    async def update(self, resource_id: UUID, data: CourseUpdate, user: User) -> Course:
        self.require_role(user, Role.PROFESSOR)
        async with self.uow() as uow:
            course = await self.course(uow, resource_id, lock=True)
            self.require_professor(user, course)
            updated = await uow.courses.update(
                resource_id, data.model_dump(exclude_unset=True)
            )
        if self.store:
            await self.store.invalidate(resource_id)
        return Course.model_validate(updated)

    async def delete(self, resource_id: UUID, user: User) -> None:
        self.require_role(user, Role.ADMIN)
        async with self.uow() as uow:
            await self.course(uow, resource_id, lock=True)
            await uow.courses.delete(resource_id)
        if self.store:
            await self.store.invalidate(resource_id)
