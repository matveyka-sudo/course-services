from abc import ABC, abstractmethod
from contextlib import AsyncExitStack
from types import TracebackType
from typing import Self

from src.application import ports
from src.core.database import Database
from src.infrastructure.outbox_repository import OutboxRepository
from src.infrastructure.repository_adapter import (
    ArtifactAdapter,
    AssignmentAdapter,
    CourseAdapter,
    IdempotencyAdapter,
    ReviewAdapter,
    SubmissionAdapter,
)


class Transaction[T](ABC):
    courses: ports.CourseRepositoryPort
    assignments: ports.AssignmentRepositoryPort
    submissions: ports.SubmissionRepositoryPort
    reviews: ports.ReviewRepositoryPort
    artifacts: ports.ArtifactRepositoryPort
    idempotency: ports.IdempotencyRepositoryPort
    outbox: ports.OutboxRepositoryPort

    def __init__(self, source: T, *, readonly: bool = False) -> None:
        self.source = source
        self.readonly = readonly
        self.transaction: AsyncExitStack | None = None

    @abstractmethod
    async def open(self, stack: AsyncExitStack) -> None: ...

    async def __aenter__(self) -> Self:
        if self.transaction is not None:
            raise RuntimeError("Unit of Work is already open")
        async with AsyncExitStack() as stack:
            await self.open(stack)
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


class UnitOfWork(Transaction[Database]):
    async def open(self, stack: AsyncExitStack) -> None:
        connection = await stack.enter_async_context(
            self.source.transaction(readonly=self.readonly)
        )
        self.courses = CourseAdapter(connection)
        self.assignments = AssignmentAdapter(connection)
        self.submissions = SubmissionAdapter(connection)
        self.reviews = ReviewAdapter(connection)
        self.artifacts = ArtifactAdapter(connection)
        self.idempotency = IdempotencyAdapter(connection)
        self.outbox = OutboxRepository(connection)


class UnitOfWorkFactory:
    def __init__(self, database: Database) -> None:
        self.database = database

    def __call__(self, *, readonly: bool = False) -> UnitOfWork:
        return UnitOfWork(self.database, readonly=readonly)
