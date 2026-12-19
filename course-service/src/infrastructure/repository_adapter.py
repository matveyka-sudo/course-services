from typing import Any
from uuid import UUID

from asyncpg import UniqueViolationError

from src.core.database import Connection
from src.core.exceptions import review_exists
from src.web.repository.artifacts import ArtifactRepository
from src.web.repository.assignments import AssignmentRepository
from src.web.repository.base import Repository
from src.web.repository.courses import CourseRepository
from src.web.repository.idempotency import IdempotencyRepository
from src.web.repository.reviews import ReviewRepository
from src.web.repository.submissions import SubmissionRepository
from src.web.schemas.users import User


class RepositoryAdapter:
    def __init__(self, connection: Connection, repository: type[Repository]) -> None:
        self.connection = connection
        self.repository = repository

    async def get(
        self, resource_id: UUID, *, lock: bool = False
    ) -> dict[str, Any] | None:
        return await self.repository.get(self.connection, resource_id, lock=lock)

    async def create(self, values: dict[str, Any]) -> dict[str, Any]:
        return await self.repository.create(self.connection, values)

    async def update(
        self, resource_id: UUID, values: dict[str, Any]
    ) -> dict[str, Any] | None:
        return await self.repository.update(self.connection, resource_id, values)

    async def delete(self, resource_id: UUID) -> None:
        await self.repository.delete(self.connection, resource_id)


class CourseAdapter(RepositoryAdapter):
    def __init__(self, connection: Connection) -> None:
        super().__init__(connection, CourseRepository)

    async def can_read(self, resource_id: UUID, user: User) -> bool:
        return await CourseRepository.can_read(self.connection, resource_id, user)

    async def page(
        self, offset: int, limit: int, user: User | None = None
    ) -> tuple[list[dict[str, Any]], int]:
        return await CourseRepository.page(self.connection, offset, limit, user)


class AssignmentAdapter(RepositoryAdapter):
    def __init__(self, connection: Connection) -> None:
        super().__init__(connection, AssignmentRepository)

    async def page(
        self, user: User, offset: int, limit: int
    ) -> tuple[list[dict[str, Any]], int]:
        return await AssignmentRepository.page(self.connection, user, offset, limit)


class SubmissionAdapter(RepositoryAdapter):
    def __init__(self, connection: Connection) -> None:
        super().__init__(connection, SubmissionRepository)

    async def count_attempts(self, assignment_id: UUID, student_id: int) -> int:
        return await SubmissionRepository.count_attempts(
            self.connection, assignment_id, student_id
        )

    async def page(
        self, user: User, offset: int, limit: int
    ) -> tuple[list[dict[str, Any]], int]:
        return await SubmissionRepository.page(self.connection, user, offset, limit)


class ReviewAdapter(RepositoryAdapter):
    def __init__(self, connection: Connection) -> None:
        super().__init__(connection, ReviewRepository)

    async def create(self, values: dict[str, Any]) -> dict[str, Any]:
        try:
            return await super().create(values)
        except UniqueViolationError as exc:
            if getattr(exc, "constraint_name", None) == "reviews_submission_id_key":
                raise review_exists() from exc
            raise

    async def for_submission(self, submission_id: UUID) -> dict[str, Any] | None:
        return await ReviewRepository.for_submission(self.connection, submission_id)


class ArtifactAdapter(RepositoryAdapter):
    def __init__(self, connection: Connection) -> None:
        super().__init__(connection, ArtifactRepository)

    async def for_submission(self, submission_id: UUID) -> list[dict[str, Any]]:
        return await ArtifactRepository.for_submission(self.connection, submission_id)


class IdempotencyAdapter:
    def __init__(self, connection: Connection) -> None:
        self.connection = connection

    async def lock(self, scope: str) -> None:
        await IdempotencyRepository.lock(self.connection, scope)

    async def get(
        self, user_id: int, operation: str, key: str
    ) -> dict[str, Any] | None:
        return await IdempotencyRepository.get(self.connection, user_id, operation, key)

    async def save(
        self,
        user_id: int,
        operation: str,
        key: str,
        fingerprint: str,
        *,
        response: dict[str, Any],
    ) -> None:
        await IdempotencyRepository.save(
            self.connection, user_id, operation, key, fingerprint, response=response
        )
