from hashlib import sha256
from uuid import UUID

from src.application.ports import UnitOfWorkPort
from src.core.exceptions import ServiceError, not_found
from src.web.schemas.submissions import SubmissionStatus

CHECKER_ID = -1
SOURCE = "webhook:checker"


class CompleteSubmissionUseCase:
    def __init__(self, uow: UnitOfWorkPort) -> None:
        self.uow = uow

    async def execute(self, event_id: UUID, submission_id: UUID) -> None:
        events = self.uow.idempotency
        key = str(event_id)
        fingerprint = sha256(submission_id.bytes).hexdigest()
        await events.lock(f"{SOURCE}:{key}")
        previous = await events.get(CHECKER_ID, SOURCE, key)
        if previous:
            if previous["fingerprint"] != fingerprint:
                raise ServiceError(
                    409, "EVENT_CONFLICT", "Событие относится к другому решению"
                )
            return

        submission = await self.uow.submissions.get(submission_id, lock=True)
        if submission is None:
            raise not_found("SUBMISSION")
        if submission["status"] != SubmissionStatus.COMPLETED:
            await self.uow.submissions.update(
                submission_id, {"status": SubmissionStatus.COMPLETED}
            )
        await events.save(
            CHECKER_ID,
            SOURCE,
            key,
            fingerprint,
            response={"submission_id": str(submission_id)},
        )
