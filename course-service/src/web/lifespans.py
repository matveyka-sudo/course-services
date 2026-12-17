import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from src.infrastructure.storage import open_storage
from src.web.services.checker import CheckerService

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan_app(app: FastAPI) -> AsyncIterator[None]:
    settings = app.state.settings
    async with open_storage(settings.database) as (database, uow_factory):
        async with httpx.AsyncClient(timeout=settings.checker.timeout) as client:
            app.state.database = database
            app.state.uow_factory = uow_factory
            app.state.checker = CheckerService(uow_factory, client, settings.checker)
            logger.info("Application started")
            yield
    logger.info("Application stopped")
