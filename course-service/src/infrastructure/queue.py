import asyncio
import logging
from collections.abc import Awaitable, Callable
from uuid import UUID

from taskiq import SendTaskError
from taskiq_redis import ListQueueBroker

from src.core.config import Settings
from src.infrastructure.orm.database import database_namespace

logger = logging.getLogger(__name__)


class CheckQueue:
    def __init__(
        self, settings: Settings, process: Callable[[UUID], Awaitable[bool]]
    ) -> None:
        self.timeout = settings.redis.timeout
        namespace = database_namespace(settings.database)
        self.broker = ListQueueBroker(
            settings.broker_url.get_secret_value(),
            queue_name=f"{namespace}:{settings.queue.name}",
            max_connection_pool_size=settings.redis.connections,
            socket_connect_timeout=self.timeout,
            socket_timeout=None,
        )

        @self.broker.task(task_name="check_submission")
        async def check_submission(submission_id: str) -> None:
            await process(UUID(submission_id))

        self.task = check_submission

    async def publish(self, submission_id: UUID) -> bool:
        try:
            async with asyncio.timeout(self.timeout):
                await self.task.kiq(str(submission_id))
            return True
        except SendTaskError, TimeoutError:
            logger.warning("Queue unavailable, retained submission %s", submission_id)
            return False
