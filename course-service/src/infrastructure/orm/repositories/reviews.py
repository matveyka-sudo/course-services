from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.core.exceptions import review_exists
from src.infrastructure.orm.models import ReviewModel
from src.infrastructure.orm.repositories.base import Repository


class ReviewRepository(Repository[ReviewModel]):
    model = ReviewModel

    async def create(self, values: dict[str, Any]) -> dict[str, Any]:
        try:
            return await super().create(values)
        except IntegrityError as exc:
            if "UNIQUE constraint failed: reviews.submission_id" in str(exc.orig):
                raise review_exists() from exc
            cause = exc.orig.__cause__ if exc.orig else None
            if (
                getattr(cause, "sqlstate", None) == "23505"
                and getattr(cause, "constraint_name", None)
                == "reviews_submission_id_key"
            ):
                raise review_exists() from exc
            raise

    async def for_submission(self, submission_id: UUID) -> dict[str, Any] | None:
        query = select(ReviewModel).where(ReviewModel.submission_id == submission_id)
        review = await self.session.scalar(query)
        return self.to_dict(review) if review else None
