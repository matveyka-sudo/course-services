import hmac
import time
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import ValidationError

from src.application.complete_submission import CompleteSubmissionUseCase
from src.core.config import CheckerSettings
from src.core.exceptions import ServiceError
from src.web.dependencies import UnitOfWorkDependency
from src.web.schemas.base import BaseSchemaModel

router = APIRouter(prefix="/webhooks", tags=["Webhooks"])


class CheckerEvent(BaseSchemaModel):
    event_id: UUID
    event: Literal["submission.completed"]
    submission_id: UUID


async def read_event(request: Request, settings: CheckerSettings) -> CheckerEvent:
    secret = settings.webhook_secret.get_secret_value()
    if not secret:
        raise ServiceError(503, "WEBHOOK_DISABLED", "Секрет webhook не настроен")
    timestamp = request.headers.get("X-Webhook-Timestamp", "")
    signature = request.headers.get("X-Webhook-Signature", "")
    if not (timestamp.isascii() and timestamp.isdecimal() and len(timestamp) <= 12):
        raise ServiceError(401, "INVALID_TIMESTAMP", "Некорректная метка времени")
    if abs(time.time() - int(timestamp)) > settings.webhook_tolerance:
        raise ServiceError(
            401, "EXPIRED_TIMESTAMP", "Метка времени вне допустимого интервала"
        )
    body = await request.body()
    expected = hmac.new(
        secret.encode(), timestamp.encode() + b"." + body, "sha256"
    ).hexdigest()
    if not signature.isascii() or not hmac.compare_digest(expected, signature):
        raise ServiceError(401, "INVALID_SIGNATURE", "Некорректная подпись")
    try:
        return CheckerEvent.model_validate_json(body)
    except ValidationError as exc:
        raise ServiceError(422, "INVALID_EVENT", "Некорректное событие") from exc


@router.post("/checker", status_code=204)
async def checker_webhook(request: Request, uow: UnitOfWorkDependency) -> None:
    event = await read_event(request, request.app.state.settings.checker)
    async with uow() as work:
        await CompleteSubmissionUseCase(work).execute(
            event.event_id, event.submission_id
        )
