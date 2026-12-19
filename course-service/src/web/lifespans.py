import logging
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

import httpx
from fastapi import FastAPI

from src.infrastructure.outbox_worker import OutboxWorker
from src.infrastructure.queue import CheckQueue
from src.infrastructure.redis_store import RedisStore
from src.infrastructure.storage import open_storage
from src.web.services.checker import CheckerService

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan_app(app: FastAPI) -> AsyncIterator[None]:
    settings = app.state.settings
    async with AsyncExitStack() as stack:
        database, factory = await stack.enter_async_context(
            open_storage(settings.database)
        )
        client = await stack.enter_async_context(httpx.AsyncClient())
        checker = CheckerService(factory, client, settings.checker)
        app.state.database = database
        app.state.uow_factory = factory
        app.state.checker = checker
        app.state.store = None
        app.state.queue = None
        if settings.redis.url.get_secret_value():
            store = RedisStore(settings)
            stack.push_async_callback(store.client.aclose)
            app.state.store = store
        if settings.checker.url and settings.broker_url.get_secret_value():
            worker = OutboxWorker(factory, checker, settings=settings.queue)
            queue = CheckQueue(settings, worker.process_once)
            await queue.broker.startup()
            stack.push_async_callback(queue.broker.shutdown)
            app.state.queue = queue
        logger.info("Application started")
        yield
    logger.info("Application stopped")
