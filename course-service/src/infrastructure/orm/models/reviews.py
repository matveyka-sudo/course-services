from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql.functions import now

from src.infrastructure.orm.base import Base

if TYPE_CHECKING:
    from src.infrastructure.orm.models.submissions import SubmissionModel


class ReviewModel(Base):
    __tablename__ = "reviews"
    __table_args__ = (CheckConstraint("grade BETWEEN 0 AND 100"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    submission_id: Mapped[UUID] = mapped_column(
        ForeignKey("submissions.id", ondelete="CASCADE"), unique=True
    )
    professor_id: Mapped[int] = mapped_column(BigInteger)
    grade: Mapped[int]
    comment: Mapped[str] = mapped_column(Text, server_default=text("''"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=now()
    )

    submission: Mapped[SubmissionModel] = relationship(back_populates="review")
