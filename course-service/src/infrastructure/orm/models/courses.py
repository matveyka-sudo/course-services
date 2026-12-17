from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Index,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql.functions import now

from src.infrastructure.orm.base import Base

if TYPE_CHECKING:
    from src.infrastructure.orm.models.assignments import AssignmentModel


class CourseModel(Base):
    __tablename__ = "courses"

    __table_args__ = (
        CheckConstraint("professor_id >= 0"),
        CheckConstraint("status IN ('DRAFT', 'PUBLISHED', 'COMPLETED', 'ARCHIVED')"),
        Index("courses_created_idx", text("created_at DESC"), "id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    title: Mapped[str] = mapped_column(String(256))
    description: Mapped[str] = mapped_column(String(2048), server_default="")
    professor_id: Mapped[int] = mapped_column(BigInteger)
    student_ids: Mapped[list[int]] = mapped_column(
        ARRAY(BigInteger), server_default=text("'{}'::bigint[]")
    )
    status: Mapped[str] = mapped_column(Text, server_default="DRAFT")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=now()
    )

    assignments: Mapped[list[AssignmentModel]] = relationship(
        back_populates="course", passive_deletes="all"
    )
