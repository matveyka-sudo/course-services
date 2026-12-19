import asyncio
import subprocess
import sys

import asyncpg
import uvicorn
from alembic import command
from alembic.config import Config

from src.core.config import DatabaseSettings, get_settings


async def wait_for_postgres(settings: DatabaseSettings) -> None:
    async with asyncio.timeout(settings.command_timeout * 6):
        while True:
            try:
                connection = await asyncpg.connect(settings.dsn.get_secret_value())
            except OSError, asyncpg.CannotConnectNowError:
                await asyncio.sleep(1)
            else:
                await connection.close()
                return


def main() -> None:
    settings = get_settings()
    if settings.database.engine == "postgresql":
        asyncio.run(wait_for_postgres(settings.database))
    command.upgrade(Config("alembic.ini"), "head")
    if "--migrate-only" in sys.argv:
        return
    with subprocess.Popen(
        [sys.executable, "-m", "src.infrastructure.outbox_worker"]
    ) as worker:
        try:
            uvicorn.run("src.main:app", host="127.0.0.1", port=8000)
        finally:
            worker.terminate()


if __name__ == "__main__":
    main()
