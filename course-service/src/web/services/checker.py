import httpx

from src.application.check_submission import CheckSubmissionUseCase
from src.application.ports import UnitOfWorkFactoryPort, UnitOfWorkPort
from src.core.config import CheckerSettings
from src.core.exceptions import CheckerError
from src.infrastructure.checker import HttpChecker
from src.infrastructure.http_client import HttpClient
from src.web.schemas.submissions import Submission


class CheckerService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactoryPort,
        client: httpx.AsyncClient,
        settings: CheckerSettings,
    ) -> None:
        self.uow = uow_factory
        self.settings = settings
        self.gateway = HttpChecker(HttpClient(client, settings), settings.url or "")
        self.use_case = CheckSubmissionUseCase(uow_factory, self.gateway)

    async def check(
        self, submission: Submission, *, uow: UnitOfWorkPort | None = None
    ) -> bool:
        if not self.settings.url:
            return False
        try:
            await self.use_case.execute(submission, uow)
        except CheckerError:
            if uow is not None:
                raise
            return False
        return True
