from contextlib import AsyncExitStack

from sqlalchemy import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.core.config import DatabaseSettings


class ORMDatabase:
    def __init__(self, settings: DatabaseSettings) -> None:
        self.settings = settings
        url = make_url(settings.dsn.get_secret_value()).set(
            drivername="postgresql+asyncpg"
        )
        self.engine = create_async_engine(
            url,
            pool_size=settings.min_pool_size,
            max_overflow=settings.max_pool_size - settings.min_pool_size,
            connect_args={"command_timeout": settings.command_timeout},
            hide_parameters=True,
        )
        self.sessions = async_sessionmaker(
            self.engine, expire_on_commit=False, close_resets_only=False
        )

    async def connect(self) -> None:
        async with AsyncExitStack() as stack:
            for _ in range(self.settings.min_pool_size):
                await stack.enter_async_context(self.engine.connect())

    async def close(self) -> None:
        await self.engine.dispose()
