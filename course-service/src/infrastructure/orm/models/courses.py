from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    Index,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql.functions import FunctionElement, now

from src.infrastructure.orm.base import Base

if TYPE_CHECKING:
    from src.infrastructure.orm.models.assignments import AssignmentModel


class EmptyStudents(FunctionElement[list[int]]):
    inherit_cache = True


@compiles(EmptyStudents)
def empty_array(*_args: Any, **_kwargs: Any) -> str:
    return "'{}'::bigint[]"


@compiles(EmptyStudents, "sqlite")
def empty_json(*_args: Any, **_kwargs: Any) -> str:
    return "'[]'"


class CourseModel(Base):
    __tablename__ = "courses"

    __table_args__ = (
        CheckConstraint("professor_id >= 0"),
        CheckConstraint("status IN ('DRAFT', 'PUBLISHED', 'COMPLETED', 'ARCHIVED')"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    title: Mapped[str] = mapped_column(String(256))
    description: Mapped[str] = mapped_column(String(2048), server_default=text("''"))
    professor_id: Mapped[int] = mapped_column(BigInteger)
    student_ids: Mapped[list[int]] = mapped_column(
        ARRAY(BigInteger).with_variant(JSON(), "sqlite"), server_default=EmptyStudents()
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


Index("courses_created_idx", CourseModel.created_at.desc(), CourseModel.id)
