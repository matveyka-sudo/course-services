from typing import Literal

import httpx
from pydantic import BaseModel

from src.core.logging import request_id_context
from src.infrastructure.http_client import HttpClient
from src.web.schemas.submissions import Submission, SubmissionStatus


class CheckerResponse(BaseModel):
    status: Literal["COMPLETED"]


class HttpChecker:
    def __init__(self, client: HttpClient, url: str) -> None:
        self.client = client
        self.url = url

    @staticmethod
    def decode(response: httpx.Response) -> SubmissionStatus:
        result = CheckerResponse.model_validate_json(response.content)
        return SubmissionStatus(result.status)

    async def submit(self, submission: Submission) -> SubmissionStatus:
        return await self.client.request(
            "POST",
            self.url,
            self.decode,
            json=submission.model_dump(mode="json"),
            headers={
                "Idempotency-Key": str(submission.id),
                "X-Request-ID": request_id_context.get(),
            },
        )
