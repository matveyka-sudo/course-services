class ServiceError(Exception):
    def __init__(
        self, status: int, code: str, message: str, *, retry_after: int | None = None
    ) -> None:
        self.retry_after = retry_after
        self.status = status
        self.code = code
        self.message = message
        super().__init__(message)


def not_found(entity: str, status: int = 404) -> ServiceError:
    messages = {
        "COURSE": "Курс не существует",
        "ASSIGNMENT": "Задание не найдено",
        "SUBMISSION": "Решение не существует",
        "REVIEW": "Ревью не существует",
    }
    return ServiceError(status, f"{entity}_NOT_FOUND", messages[entity])


def access_denied() -> ServiceError:
    return ServiceError(403, "ACCESS_DENIED", "Недостаточно прав доступа")


def review_exists() -> ServiceError:
    return ServiceError(
        409,
        "REVIEW_ALREADY_EXISTS",
        "Ревью уже существует; используйте PATCH для обновления",
    )


class CheckerError(Exception):
    def __init__(
        self, message: str, *, retryable: bool = True, retry_after: float = 0
    ) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.retry_after = retry_after
