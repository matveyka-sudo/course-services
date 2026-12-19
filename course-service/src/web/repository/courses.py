from typing import Any
from uuid import UUID

from src.core.database import Connection
from src.web.repository.base import Repository
from src.web.schemas.users import User


class CourseRepository(Repository):
    table = "courses"
    columns = frozenset(
        {"title", "description", "professor_id", "student_ids", "status"}
    )

    visible = """
        ($1::text = 'admin' OR ($1 = 'student' AND $2 = ANY(student_ids))
        OR ($1 = 'professor' AND $2 = professor_id))
    """

    @classmethod
    async def can_read(
        cls, connection: Connection, resource_id: UUID, user: User
    ) -> bool:
        return bool(
            await connection.fetchval(
                f"SELECT true FROM courses WHERE id = $3 AND {cls.visible}",
                user.role.value,
                user.id,
                resource_id,
            )
        )

    @classmethod
    async def page(
        cls, connection: Connection, offset: int, limit: int, user: User | None = None
    ) -> tuple[list[dict[str, Any]], int]:
        role = user.role.value if user else "admin"
        uid = user.id if user else 0
        rows = await connection.fetch(
            f"SELECT * FROM courses WHERE {cls.visible} "
            "ORDER BY created_at DESC, id LIMIT $3 OFFSET $4",
            role,
            uid,
            limit,
            offset,
        )
        total = await connection.fetchval(
            f"SELECT count(*) FROM courses WHERE {cls.visible}", role, uid
        )
        return [dict(row) for row in rows], total
