from contextlib import AsyncExitStack

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.infrastructure.orm.repositories.artifacts import ArtifactRepository
from src.infrastructure.orm.repositories.assignments import AssignmentRepository
from src.infrastructure.orm.repositories.courses import CourseRepository
from src.infrastructure.orm.repositories.idempotency import IdempotencyRepository
from src.infrastructure.orm.repositories.outbox import OutboxRepository
from src.infrastructure.orm.repositories.reviews import ReviewRepository
from src.infrastructure.orm.repositories.submissions import SubmissionRepository
from src.infrastructure.unit_of_work import Transaction


class ORMUnitOfWork(Transaction[async_sessionmaker[AsyncSession]]):
    async def open(self, stack: AsyncExitStack) -> None:
        session = await stack.enter_async_context(self.source())
        await stack.enter_async_context(session.begin())
        if session.get_bind().dialect.name == "sqlite":
            await session.execute(
                text(
                    "PRAGMA query_only=ON" if self.readonly else "PRAGMA query_only=OFF"
                )
            )
            mode = "BEGIN" if self.readonly else "BEGIN IMMEDIATE"
        elif self.readonly:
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


class ORMUnitOfWorkFactory:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions

    def __call__(self, *, readonly: bool = False) -> ORMUnitOfWork:
        return ORMUnitOfWork(self.sessions, readonly=readonly)
