from contextlib import AbstractAsyncContextManager
from types import TracebackType
from typing import Self

from src.core.database import Connection, Database
from src.infrastructure.outbox_repository import OutboxRepository
from src.infrastructure.repository_adapter import (
    ArtifactAdapter,
    AssignmentAdapter,
    CourseAdapter,
    IdempotencyAdapter,
    ReviewAdapter,
    SubmissionAdapter,
)


class UnitOfWork:
    def __init__(self, database: Database, *, readonly: bool = False) -> None:
        self.db = database
        self.readonly = readonly
        self.transaction: AbstractAsyncContextManager[Connection] | None = None
        self.courses: CourseAdapter
        self.assignments: AssignmentAdapter
        self.submissions: SubmissionAdapter
        self.reviews: ReviewAdapter
        self.artifacts: ArtifactAdapter
        self.idempotency: IdempotencyAdapter
        self.outbox: OutboxRepository

    async def __aenter__(self) -> Self:
        if self.transaction is not None:
            raise RuntimeError("Unit of Work is already open")

        transaction = self.db.transaction(readonly=self.readonly)
        self.transaction = transaction
        try:
            connection = await transaction.__aenter__()
            try:
                courses = CourseAdapter(connection)
                assignments = AssignmentAdapter(connection)
                submissions = SubmissionAdapter(connection)
                reviews = ReviewAdapter(connection)
                artifacts = ArtifactAdapter(connection)
                idempotency = IdempotencyAdapter(connection)
                outbox = OutboxRepository(connection)
            except BaseException as exc:
                await transaction.__aexit__(type(exc), exc, exc.__traceback__)
                raise
        except BaseException:
            self.transaction = None
            raise

        self.courses = courses
        self.assignments = assignments
        self.submissions = submissions
        self.reviews = reviews
        self.artifacts = artifacts
        self.idempotency = idempotency
        self.outbox = outbox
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


class UnitOfWorkFactory:
    def __init__(self, database: Database) -> None:
        self.database = database

    def __call__(self, *, readonly: bool = False) -> UnitOfWork:
        return UnitOfWork(self.database, readonly=readonly)
