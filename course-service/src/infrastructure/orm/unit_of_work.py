from contextlib import AsyncExitStack
from types import TracebackType
from typing import Self

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.infrastructure.orm.repositories.artifacts import ArtifactRepository
from src.infrastructure.orm.repositories.assignments import AssignmentRepository
from src.infrastructure.orm.repositories.courses import CourseRepository
from src.infrastructure.orm.repositories.idempotency import IdempotencyRepository
from src.infrastructure.orm.repositories.outbox import OutboxRepository
from src.infrastructure.orm.repositories.reviews import ReviewRepository
from src.infrastructure.orm.repositories.submissions import SubmissionRepository


class ORMUnitOfWork:
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], *, readonly: bool = False
    ) -> None:
        self.sessions = sessions
        self.readonly = readonly
        self.transaction: AsyncExitStack | None = None
        self.courses: CourseRepository
        self.assignments: AssignmentRepository
        self.submissions: SubmissionRepository
        self.reviews: ReviewRepository
        self.artifacts: ArtifactRepository
        self.idempotency: IdempotencyRepository
        self.outbox: OutboxRepository

    async def __aenter__(self) -> Self:
        if self.transaction is not None:
            raise RuntimeError("Unit of Work is already open")

        async with AsyncExitStack() as stack:
            session = await stack.enter_async_context(self.sessions())
            await stack.enter_async_context(session.begin())
            if self.readonly:
                mode = "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
            else:
                mode = "SET TRANSACTION ISOLATION LEVEL READ COMMITTED READ WRITE"
            await session.execute(text(mode))

            self.courses = CourseRepository(session)
            self.assignments = AssignmentRepository(session)
            self.submissions = SubmissionRepository(session)
            self.reviews = ReviewRepository(session)
            self.artifacts = ArtifactRepository(session)
            self.idempotency = IdempotencyRepository(session)
            self.outbox = OutboxRepository(session)
            self.transaction = stack.pop_all()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if self.transaction is None:
            return
        try:
            await self.transaction.__aexit__(exc_type, exc, tb)
        finally:
            self.transaction = None
            del self.courses, self.assignments, self.submissions, self.reviews
            del self.artifacts, self.idempotency, self.outbox


class ORMUnitOfWorkFactory:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions

    def __call__(self, *, readonly: bool = False) -> ORMUnitOfWork:
        return ORMUnitOfWork(self.sessions, readonly=readonly)
