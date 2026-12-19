from collections.abc import Awaitable, Callable
from uuid import UUID

from fastapi import BackgroundTasks

from src.application.create_submission import CreateSubmissionUseCase
from src.application.ports import UnitOfWorkFactoryPort, UnitOfWorkPort
from src.infrastructure.redis_store import RedisStore
from src.web.schemas.base import Page
from src.web.schemas.submissions import Submission, SubmissionCreate, SubmissionQuery
from src.web.schemas.users import Role, User
from src.web.services.base import BaseService


class SubmissionService(BaseService):
    def __init__(
        self,
        uow: UnitOfWorkFactoryPort,
        process_event: Callable[[UUID], Awaitable[bool]] | None,
        store: RedisStore | None = None,
    ) -> None:
        super().__init__(uow)
        self.process_event = process_event
        self.store = store

    async def create(
        self, data: SubmissionCreate, user: User, key: str, background: BackgroundTasks
    ) -> Submission:
        self.require_role(user, Role.STUDENT)
        if self.store:
            await self.store.limit_submission(user.id)

        async def save(uow: UnitOfWorkPort) -> Submission:
            return await CreateSubmissionUseCase(uow).execute(data, user)

        result, created = await self.create_once(
            user,
            "create_submission",
            key,
            data.model_dump(mode="json"),
            Submission,
            action=save,
        )
        if created and self.process_event is not None:
            background.add_task(self.process_event, result.id)
        return result

    async def list(self, query: SubmissionQuery, user: User) -> Page[Submission]:
        self.require_role(user, Role.STUDENT, Role.PROFESSOR)
        async with self.uow(readonly=True) as uow:
            rows, total = await uow.submissions.page(user, query.offset, query.limit)
            return self.page(Submission, rows, total, query.offset, query.limit)

    async def get(self, resource_id: UUID, user: User) -> Submission:
        async with self.uow(readonly=True) as uow:
            return Submission.model_validate(
                await self.submission(uow, user, resource_id)
            )
