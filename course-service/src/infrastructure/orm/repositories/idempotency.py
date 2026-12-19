from typing import Any

from sqlalchemy import BigInteger, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.infrastructure.locks import advisory_lock_id
from src.infrastructure.orm.models import IdempotencyModel


class IdempotencyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def lock(self, scope: str) -> None:
        if self.session.get_bind().dialect.name == "sqlite":
            return
        lock_id = literal(advisory_lock_id(scope), BigInteger)
        await self.session.execute(select(func.pg_advisory_xact_lock(lock_id)))

    async def get(
        self, user_id: int, operation: str, key: str
    ) -> dict[str, Any] | None:
        record = await self.session.get(IdempotencyModel, (user_id, operation, key))
        if record is None:
            return None
        return {"fingerprint": record.fingerprint, "response": record.response}

    async def save(
        self,
        user_id: int,
        operation: str,
        key: str,
        fingerprint: str,
        *,
        response: dict[str, Any],
    ) -> None:
        record = IdempotencyModel(
            user_id=user_id,
            operation=operation,
            key=key,
            fingerprint=fingerprint,
            response=response,
        )
        self.session.add(record)
        await self.session.flush()
