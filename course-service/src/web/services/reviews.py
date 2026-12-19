from uuid import UUID

from src.application.ports import UnitOfWorkPort
from src.core.exceptions import not_found, review_exists
from src.web.schemas.reviews import Review, ReviewCreate, ReviewUpdate
from src.web.schemas.users import Role, User
from src.web.services.base import BaseService


class ReviewService(BaseService):
    async def create(
        self, submission_id: UUID, data: ReviewCreate, user: User, key: str
    ) -> Review:
        self.require_role(user, Role.PROFESSOR)

        async def save(uow: UnitOfWorkPort) -> Review:
            await self.submission(uow, user, submission_id, lock=True)
            if await uow.reviews.for_submission(submission_id):
                raise review_exists()
            values = {
                **data.model_dump(),
                "submission_id": submission_id,
                "professor_id": user.id,
            }
            return Review.model_validate(await uow.reviews.create(values))

        payload = {**data.model_dump(mode="json"), "submission_id": str(submission_id)}
        result, _ = await self.create_once(
            user, "create_review", key, payload, Review, action=save
        )
        return result

    async def get(self, submission_id: UUID, user: User) -> Review:
        async with self.uow(readonly=True) as uow:
            await self.submission(uow, user, submission_id, missing="REVIEW")
            review = await uow.reviews.for_submission(submission_id)
            if review is None:
                raise not_found("REVIEW")
            return Review.model_validate(review)

    async def update(
        self, submission_id: UUID, data: ReviewUpdate, user: User
    ) -> Review:
        self.require_role(user, Role.PROFESSOR)
        async with self.uow() as uow:
            await self.submission(uow, user, submission_id, lock=True, missing="REVIEW")
            review = await uow.reviews.for_submission(submission_id)
            if review is None:
                raise not_found("REVIEW")
            updated = await uow.reviews.update(
                review["id"], data.model_dump(exclude_unset=True)
            )
            return Review.model_validate(updated)
