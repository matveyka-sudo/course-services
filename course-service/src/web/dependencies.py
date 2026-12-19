from typing import Annotated, cast
from uuid import UUID

import jwt
from fastapi import Depends, Header, Path, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import ValidationError

from src.application.ports import UnitOfWorkFactoryPort
from src.core.exceptions import ServiceError
from src.infrastructure.outbox_worker import OutboxWorker
from src.web.schemas.users import User
from src.web.services.artifacts import ArtifactService
from src.web.services.assignments import AssignmentService
from src.web.services.checker import CheckerService
from src.web.services.courses import CourseService
from src.web.services.reviews import ReviewService
from src.web.services.submissions import SubmissionService

bearer = HTTPBearer(auto_error=False, scheme_name="bearerAuth")


async def get_uow_factory(request: Request) -> UnitOfWorkFactoryPort:
    return cast(UnitOfWorkFactoryPort, request.app.state.uow_factory)


async def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> User:
    if credentials is None:
        if request.headers.get("Authorization"):
            raise ServiceError(401, "TOKEN_INVALID", "Токен недействителен")
        raise ServiceError(401, "TOKEN_MISSING", "Токен отсутствует")
    settings = request.app.state.settings.auth
    secret = settings.secret.get_secret_value()
    if not secret:
        raise ServiceError(401, "TOKEN_INVALID", "Не настроена проверка токенов")
    try:
        payload = jwt.decode(
            credentials.credentials,
            secret,
            algorithms=["HS256"],
            issuer=settings.issuer,
            audience=settings.audience,
            options={
                "require": ["sub", "role", "exp"],
                "verify_aud": settings.audience is not None,
            },
        )
        if (
            not isinstance(payload["sub"], str)
            or not payload["sub"].isascii()
            or not payload["sub"].isdigit()
        ):
            raise ValueError("Invalid subject")
        return User(id=int(payload["sub"]), role=payload["role"])
    except jwt.ExpiredSignatureError as exc:
        raise ServiceError(401, "TOKEN_EXPIRED", "Токен истёк") from exc
    except (jwt.InvalidTokenError, ValidationError, ValueError, TypeError) as exc:
        raise ServiceError(401, "TOKEN_INVALID", "Токен недействителен") from exc


async def get_idempotency_key(
    value: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> str:
    if value is None:
        raise ServiceError(
            422, "IDEMPOTENCY_KEY_MISSING", "Заголовок Idempotency-Key обязателен"
        )
    if not value.strip():
        raise ServiceError(
            422, "VALIDATION_ERROR", "Idempotency-Key не может быть пустым"
        )
    return value


ResourceId = Annotated[UUID, Path(alias="id")]

UnitOfWorkDependency = Annotated[UnitOfWorkFactoryPort, Depends(get_uow_factory)]
CurrentUser = Annotated[User, Depends(get_current_user)]
IdempotencyKey = Annotated[str, Depends(get_idempotency_key)]


async def get_course_service(
    request: Request, uow: UnitOfWorkDependency
) -> CourseService:
    return CourseService(uow, request.app.state.store)


async def get_assignment_service(uow: UnitOfWorkDependency) -> AssignmentService:
    return AssignmentService(uow)


async def get_submission_service(
    request: Request, uow: UnitOfWorkDependency
) -> SubmissionService:
    checker = cast(CheckerService, request.app.state.checker)
    queue = request.app.state.queue
    process = None
    if checker.settings.url:
        if queue is not None:
            process = queue.publish
        else:
            worker = OutboxWorker(
                uow, checker, settings=request.app.state.settings.queue
            )
            process = worker.process_once
    return SubmissionService(uow, process, request.app.state.store)


async def get_review_service(uow: UnitOfWorkDependency) -> ReviewService:
    return ReviewService(uow)


async def get_artifact_service(
    request: Request, uow: UnitOfWorkDependency
) -> ArtifactService:
    return ArtifactService(uow, request.app.state.settings.max_upload_bytes)


Courses = Annotated[CourseService, Depends(get_course_service)]
Assignments = Annotated[AssignmentService, Depends(get_assignment_service)]
Submissions = Annotated[SubmissionService, Depends(get_submission_service)]
Reviews = Annotated[ReviewService, Depends(get_review_service)]
Artifacts = Annotated[ArtifactService, Depends(get_artifact_service)]
