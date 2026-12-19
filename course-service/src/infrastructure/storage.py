from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from src.application.ports import UnitOfWorkFactoryPort
from src.core.config import DatabaseSettings
from src.core.database import Database
from src.infrastructure.orm.database import ORMDatabase
from src.infrastructure.orm.unit_of_work import ORMUnitOfWorkFactory
from src.infrastructure.unit_of_work import UnitOfWorkFactory


@asynccontextmanager
async def open_storage(
    settings: DatabaseSettings,
) -> AsyncIterator[tuple[Database | ORMDatabase, UnitOfWorkFactoryPort]]:
    database: Database | ORMDatabase
    factory: UnitOfWorkFactoryPort
    if settings.engine == "sqlite" or settings.backend == "orm":
        database = ORMDatabase(settings)
        factory = ORMUnitOfWorkFactory(database.sessions)
    else:
        database = Database(settings)
        factory = UnitOfWorkFactory(database)

    try:
        await database.connect()
        yield database, factory
    finally:
        await database.close()
