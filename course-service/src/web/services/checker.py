import asyncio
import logging
from uuid import UUID

import httpx

from src.application.ports import UnitOfWorkFactoryPort, UnitOfWorkPort
from src.core.config import CheckerSettings
from src.core.logging import request_id_context
from src.web.schemas.submissions import Submission, SubmissionStatus

logger = logging.getLogger(__name__)


class CheckerService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactoryPort,
        client: httpx.AsyncClient,
        settings: CheckerSettings,
    ) -> None:
        self.uow = uow_factory
        self.client = client
        self.settings = settings
        self.semaphore = asyncio.Semaphore(settings.concurrency)

    async def set_status(
        self,
        resource_id: UUID,
        status: SubmissionStatus,
        uow: UnitOfWorkPort | None = None,
    ) -> None:
        if uow is None:
            async with self.uow() as new_uow:
                await self.set_status(resource_id, status, new_uow)
        else:
            await uow.submissions.update(resource_id, {"status": status})

    async def check(
        self, submission: Submission, *, uow: UnitOfWorkPort | None = None
    ) -> bool:
        if not self.settings.url:
            return False
        try:
            await self.set_status(submission.id, SubmissionStatus.PENDING, uow)
            async with asyncio.timeout(self.settings.timeout):
                async with self.semaphore:
                    await self.set_status(
                        submission.id, SubmissionStatus.PROCESSING, uow
                    )
                    response = await self.client.post(
                        self.settings.url,
                        json=submission.model_dump(mode="json"),
                        headers={
                            "Idempotency-Key": str(submission.id),
                            "X-Request-ID": request_id_context.get(),
                        },
                    )
                    response.raise_for_status()
                    body = response.json()
                    if (
                        not isinstance(body, dict)
                        or body.get("status") != SubmissionStatus.COMPLETED
                    ):
                        raise ValueError("Checker did not return COMPLETED")
            await self.set_status(submission.id, SubmissionStatus.COMPLETED, uow)
            logger.info("Submission check completed submission_id=%s", submission.id)
            return True
        except asyncio.CancelledError:
            await self.set_status(submission.id, SubmissionStatus.FAILED, uow)
            raise
        except httpx.HTTPError, TimeoutError, ValueError:
            await self.set_status(submission.id, SubmissionStatus.FAILED, uow)
            logger.warning("Submission check failed submission_id=%s", submission.id)
            return False
