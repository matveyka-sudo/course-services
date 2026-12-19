from types import TracebackType
from typing import Any, Protocol, Self
from uuid import UUID

from src.web.schemas.submissions import Submission, SubmissionStatus
from src.web.schemas.users import User


class CheckerPort(Protocol):
    async def submit(self, submission: Submission) -> SubmissionStatus: ...


class LookupRepositoryPort(Protocol):
    async def get(
        self, resource_id: UUID, *, lock: bool = False
    ) -> dict[str, Any] | None: ...


class RepositoryPort(LookupRepositoryPort, Protocol):
    async def create(self, values: dict[str, Any]) -> dict[str, Any]: ...

    async def update(
        self, resource_id: UUID, values: dict[str, Any]
    ) -> dict[str, Any] | None: ...

    async def delete(self, resource_id: UUID) -> None: ...


class CourseRepositoryPort(RepositoryPort, Protocol):
    async def can_read(self, resource_id: UUID, user: User) -> bool: ...

    async def page(
        self, offset: int, limit: int, user: User | None = None
    ) -> tuple[list[dict[str, Any]], int]: ...


class AssignmentRepositoryPort(RepositoryPort, Protocol):
    async def page(
        self, user: User, offset: int, limit: int
    ) -> tuple[list[dict[str, Any]], int]: ...


class SubmissionRepositoryPort(RepositoryPort, Protocol):
    async def count_attempts(self, assignment_id: UUID, student_id: int) -> int: ...

    async def page(
        self, user: User, offset: int, limit: int
    ) -> tuple[list[dict[str, Any]], int]: ...


class ReviewRepositoryPort(RepositoryPort, Protocol):
    async def for_submission(self, submission_id: UUID) -> dict[str, Any] | None: ...


class ArtifactRepositoryPort(RepositoryPort, Protocol):
    async def for_submission(self, submission_id: UUID) -> list[dict[str, Any]]: ...


class OutboxRepositoryPort(Protocol):
    async def add(self, submission_id: UUID, payload: dict[str, Any]) -> None: ...

    async def due(self, limit: int) -> list[UUID]: ...

    async def claim(
        self, submission_id: UUID | None, lease: float
    ) -> dict[str, Any] | None: ...

    async def finish(
        self, submission_id: UUID, delivery: int, done: bool, delay: float
    ) -> bool: ...

    async def release(self, submission_id: UUID, delivery: int) -> None: ...


class IdempotencyRepositoryPort(Protocol):
    async def lock(self, scope: str) -> None: ...

    async def get(
        self, user_id: int, operation: str, key: str
    ) -> dict[str, Any] | None: ...

    async def save(
        self,
        user_id: int,
        operation: str,
        key: str,
        fingerprint: str,
        *,
        response: dict[str, Any],
    ) -> None: ...


class UnitOfWorkPort(Protocol):
    @property
    def courses(self) -> CourseRepositoryPort: ...

    @property
    def assignments(self) -> AssignmentRepositoryPort: ...

    @property
    def submissions(self) -> SubmissionRepositoryPort: ...

    @property
    def reviews(self) -> ReviewRepositoryPort: ...

    @property
    def artifacts(self) -> ArtifactRepositoryPort: ...

    @property
    def outbox(self) -> OutboxRepositoryPort: ...

    @property
    def idempotency(self) -> IdempotencyRepositoryPort: ...

    async def __aenter__(self) -> Self: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...


class UnitOfWorkFactoryPort(Protocol):
    def __call__(self, *, readonly: bool = False) -> UnitOfWorkPort: ...
