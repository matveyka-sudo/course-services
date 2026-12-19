import asyncio
import logging
from uuid import UUID

import httpx

from src.application.ports import UnitOfWorkFactoryPort
from src.core.config import CheckerSettings, DatabaseSettings, get_settings
from src.core.exceptions import CheckerError
from src.infrastructure.storage import open_storage
from src.web.schemas.submissions import Submission
from src.web.services.checker import CheckerService

logger = logging.getLogger(__name__)


class OutboxWorker:
    def __init__(
        self,
        uow: UnitOfWorkFactoryPort,
        checker: CheckerService,
        retry_delay: float | None = None,
    ) -> None:
        self.uow = uow
        self.checker = checker
        self.retry_delay = (
            checker.settings.retry_delay if retry_delay is None else retry_delay
        )

    async def process_once(self, submission_id: UUID | None = None) -> bool:
        if not self.checker.settings.url:
            return False
        async with self.uow() as uow:
            event = await uow.outbox.claim(submission_id)
            if event is None:
                return False
            submission = Submission.model_validate(event["payload"])
            done = True
            delay = self.retry_delay
            try:
                await self.checker.check(submission, uow=uow)
            except CheckerError as exc:
                done = not exc.retryable
                delay = max(delay, exc.retry_after)
            await uow.outbox.finish(submission.id, done, delay)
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
