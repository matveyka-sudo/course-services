from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql.functions import now

from src.infrastructure.orm.base import Base

if TYPE_CHECKING:
    from src.infrastructure.orm.models.courses import CourseModel
    from src.infrastructure.orm.models.submissions import SubmissionModel


class AssignmentModel(Base):
    __tablename__ = "assignments"
    __table_args__ = (
        Index("assignments_course_idx", "course_id"),
        Index("assignments_created_idx", "created_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    course_id: Mapped[UUID] = mapped_column(
        ForeignKey("courses.id", ondelete="CASCADE")
    )
    title: Mapped[str] = mapped_column(String(256))
    description: Mapped[str] = mapped_column(String(2048), server_default=text("''"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=now()
    )

    course: Mapped[CourseModel] = relationship(back_populates="assignments")
    submissions: Mapped[list[SubmissionModel]] = relationship(
        back_populates="assignment", passive_deletes="all"
    )
