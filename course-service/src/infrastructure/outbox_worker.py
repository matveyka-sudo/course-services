import asyncio
import logging
from uuid import UUID

import httpx

from src.application.ports import UnitOfWorkFactoryPort
from src.core.config import CheckerSettings, DatabaseSettings, get_settings
from src.infrastructure.storage import open_storage
from src.web.schemas.submissions import Submission, SubmissionStatus
from src.web.services.checker import CheckerService

logger = logging.getLogger(__name__)


class OutboxWorker:
    def __init__(
        self,
        uow: UnitOfWorkFactoryPort,
        checker: CheckerService,
        retry_delay: float = 5,
    ) -> None:
        self.uow = uow
        self.checker = checker
        self.retry_delay = retry_delay

    async def process_once(self, submission_id: UUID | None = None) -> bool:
        if not self.checker.settings.url:
            return False
        async with self.uow() as uow:
            event = await uow.outbox.claim(submission_id)
            if event is None:
                return False
            current = await uow.submissions.get(event["submission_id"])
            if current is None:
                return False
            success = current["status"] == SubmissionStatus.COMPLETED
            if not success:
                submission = Submission.model_validate(event["payload"])
                success = await self.checker.check(submission, uow=uow)
            await uow.outbox.finish(event["submission_id"], success, self.retry_delay)
        return True

    async def run(self) -> None:
        while True:
            try:
                if await self.process_once():
                    continue
            except Exception:
                logger.exception("Outbox processing failed; will retry")
            await asyncio.sleep(1)


async def run_worker(
    database: DatabaseSettings, checker_settings: CheckerSettings
) -> None:
    if not checker_settings.url:
        raise SystemExit("Set CHECKER__URL before starting the outbox worker")
    async with open_storage(database) as (_, uow_factory):
        async with httpx.AsyncClient(timeout=checker_settings.timeout) as client:
            checker = CheckerService(uow_factory, client, checker_settings)
            await OutboxWorker(uow_factory, checker).run()


async def main() -> None:
    settings = get_settings()
    await run_worker(settings.database, settings.checker)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
