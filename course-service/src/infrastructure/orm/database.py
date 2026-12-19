from contextlib import AsyncExitStack
from hashlib import sha256
from typing import Any

from sqlalchemy import URL, event, make_url
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from src.core.config import DatabaseSettings


def database_url(settings: DatabaseSettings) -> URL:
    if settings.engine == "sqlite":
        return URL.create("sqlite+aiosqlite", database=str(settings.sqlite_file))
    return make_url(settings.dsn.get_secret_value()).set(
        drivername="postgresql+asyncpg"
    )


def create_engine(settings: DatabaseSettings) -> AsyncEngine:
    url = database_url(settings)
    sqlite = settings.engine == "sqlite"
    connect_args: dict[str, Any] = {"command_timeout": settings.command_timeout}
    if sqlite:
        settings.sqlite_file.parent.mkdir(parents=True, exist_ok=True)
        connect_args = {"timeout": settings.command_timeout}
    elif settings.log_sql:
        connect_args["server_settings"] = settings.server_settings
    engine = create_async_engine(
        url,
        pool_size=settings.min_pool_size,
        max_overflow=settings.max_pool_size - settings.min_pool_size,
        connect_args=connect_args,
        hide_parameters=True,
    )
    if sqlite:

        @event.listens_for(engine.sync_engine, "connect")
        def configure(connection: Any, _record: Any) -> None:
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute(f"PRAGMA busy_timeout={int(settings.command_timeout*1000)}")
            cursor.close()

    return engine


class ORMDatabase:
    def __init__(self, settings: DatabaseSettings) -> None:
        self.settings = settings
        self.engine = create_engine(settings)
        self.sessions = async_sessionmaker(
            self.engine, expire_on_commit=False, close_resets_only=False
        )

    async def connect(self) -> None:
        async with AsyncExitStack() as stack:
            for _ in range(self.settings.min_pool_size):
                await stack.enter_async_context(self.engine.connect())

    async def close(self) -> None:
        await self.engine.dispose()


def database_namespace(settings: DatabaseSettings) -> str:
    url = database_url(settings)
    identifier = url.render_as_string(hide_password=True)
    return "courses:" + sha256(identifier.encode()).hexdigest()[:24]
