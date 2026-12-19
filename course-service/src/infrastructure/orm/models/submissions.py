from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql.functions import now

from src.infrastructure.orm.base import Base

if TYPE_CHECKING:
    from src.infrastructure.orm.models.artifacts import ArtifactModel
    from src.infrastructure.orm.models.assignments import AssignmentModel
    from src.infrastructure.orm.models.outbox import OutboxModel
    from src.infrastructure.orm.models.reviews import ReviewModel


class SubmissionModel(Base):
    __tablename__ = "submissions"
    __table_args__ = (
        CheckConstraint("student_id >= 0"),
        CheckConstraint("attempt BETWEEN 1 AND 10"),
        CheckConstraint(
            "status IN ('SUBMITTED','PENDING','PROCESSING','COMPLETED','FAILED')"
        ),
        UniqueConstraint("assignment_id", "student_id", "attempt"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    assignment_id: Mapped[UUID] = mapped_column(
        ForeignKey("assignments.id", ondelete="CASCADE")
    )
    student_id: Mapped[int] = mapped_column(BigInteger)
    solution: Mapped[str] = mapped_column(Text)
    attempt: Mapped[int]
    status: Mapped[str] = mapped_column(Text, server_default="SUBMITTED")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=now()
    )

    assignment: Mapped[AssignmentModel] = relationship(back_populates="submissions")
    review: Mapped[ReviewModel | None] = relationship(
        back_populates="submission", passive_deletes="all"
    )
    artifacts: Mapped[list[ArtifactModel]] = relationship(
        back_populates="submission", passive_deletes="all"
    )
    outbox: Mapped[OutboxModel | None] = relationship(
        back_populates="submission", passive_deletes="all"
    )


Index("submissions_created_idx", SubmissionModel.created_at.desc(), SubmissionModel.id)
