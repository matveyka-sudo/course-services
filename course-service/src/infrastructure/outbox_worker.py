import asyncio
import logging
from uuid import UUID

import httpx
from taskiq.api import run_receiver_task

from src.application.ports import UnitOfWorkFactoryPort
from src.core.config import QueueSettings, get_settings
from src.core.exceptions import CheckerError
from src.infrastructure.queue import CheckQueue
from src.infrastructure.storage import open_storage
from src.web.schemas.submissions import Submission, SubmissionStatus
from src.web.services.checker import CheckerService

logger = logging.getLogger(__name__)


class OutboxWorker:
    def __init__(
        self,
        uow: UnitOfWorkFactoryPort,
        checker: CheckerService,
        retry_delay: float | None = None,
        *,
        settings: QueueSettings | None = None,
    ) -> None:
        self.uow = uow
        self.checker = checker
        self.settings = settings or QueueSettings()
        self.retry_delay = (
            checker.settings.retry_delay if retry_delay is None else retry_delay
        )

    async def process_once(self, submission_id: UUID | None = None) -> bool:
        if not self.checker.settings.url:
            return False
        lease = max(self.settings.lease, self.checker.settings.timeout + 1)
        async with self.uow() as uow:
            event = await uow.outbox.claim(submission_id, lease)
            if event is None:
                return False
            submission = Submission.model_validate(event["payload"])
            delivery = event["deliveries"]
            current = await uow.submissions.get(submission.id)
            if current is None or current["status"] == SubmissionStatus.COMPLETED:
                await uow.outbox.finish(submission.id, delivery, True, 0)
                return True
        try:
            await self.deliver(submission, delivery)
        except Exception, asyncio.CancelledError:
            async with self.uow() as uow:
                await uow.outbox.release(submission.id, delivery)
            raise
        return True

    async def deliver(self, submission: Submission, delivery: int) -> None:
        done = True
        delay = 0.0
        status = SubmissionStatus.FAILED
        if delivery <= self.settings.max_deliveries:
            try:
                status = await self.checker.gateway.submit(submission)
            except CheckerError as exc:
                done = not exc.retryable or delivery == self.settings.max_deliveries
                delay = max(self.retry_delay * 2 ** (delivery - 1), exc.retry_after)
                logger.warning(
                    "Check %s, delivery %s failed: %s", submission.id, delivery, exc
                )

        async with self.uow() as uow:
            if await uow.outbox.finish(submission.id, delivery, done, delay):
                await self.checker.use_case.set_status(submission.id, status, uow)

    async def publish_pending(self, queue: CheckQueue) -> None:
        async with self.uow(readonly=True) as uow:
            pending = await uow.outbox.due(self.settings.batch_size)
        for submission_id in pending:
            if not await queue.publish(submission_id):
                break

    async def run(self, queue: CheckQueue | None = None) -> None:
        while True:
            try:
                if queue and self.checker.settings.url:
                    await self.publish_pending(queue)
                elif queue is None and await self.process_once():
                    continue
            except Exception:
                logger.exception("Outbox processing failed")
            await asyncio.sleep(self.settings.poll_interval)


async def main() -> None:
    settings = get_settings()
    async with open_storage(settings.database) as (_, factory):
        async with httpx.AsyncClient() as client:
            checker = CheckerService(factory, client, settings.checker)
            worker = OutboxWorker(factory, checker, settings=settings.queue)
            if not settings.broker_url.get_secret_value():
                await worker.run()
                return
            queue = CheckQueue(settings, worker.process_once)
            await queue.broker.startup()
            try:
                async with asyncio.TaskGroup() as group:
                    group.create_task(worker.run(queue))
                    group.create_task(
                        run_receiver_task(
                            queue.broker, max_async_tasks=settings.queue.concurrency
                        )
                    )
            finally:
                await queue.broker.shutdown()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
