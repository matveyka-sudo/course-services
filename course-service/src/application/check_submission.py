import asyncio
import logging
from uuid import UUID

from src.application.ports import CheckerPort, UnitOfWorkFactoryPort, UnitOfWorkPort
from src.core.exceptions import CheckerError, not_found
from src.web.schemas.submissions import Submission, SubmissionStatus

logger = logging.getLogger(__name__)


class CheckSubmissionUseCase:
    def __init__(self, uow: UnitOfWorkFactoryPort, checker: CheckerPort) -> None:
        self.uow = uow
        self.checker = checker

    async def set_status(
        self, submission_id: UUID, status: SubmissionStatus, uow: UnitOfWorkPort | None
    ) -> bool:
        if uow is None:
            async with self.uow() as work:
                return await self.set_status(submission_id, status, work)
        current = await uow.submissions.get(submission_id, lock=True)
        if current is None:
            raise not_found("SUBMISSION")
        if current["status"] == SubmissionStatus.COMPLETED:
            return False
        await uow.submissions.update(submission_id, {"status": status})
        return True

    async def execute(self, submission: Submission, uow: UnitOfWorkPort | None) -> None:
        for phase in (SubmissionStatus.PENDING, SubmissionStatus.PROCESSING):
            if not await self.set_status(submission.id, phase, uow):
                return
        try:
            status = await self.checker.submit(submission)
        except (CheckerError, asyncio.CancelledError) as exc:
            await self.set_status(submission.id, SubmissionStatus.FAILED, uow)
            logger.warning(
                "Submission check failed submission_id=%s: %s", submission.id, exc
            )
            raise
        await self.set_status(submission.id, status, uow)
        logger.info("Submission check completed submission_id=%s", submission.id)
