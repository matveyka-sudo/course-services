from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class AppSettings(BaseModel):
    title: str = "Course Service"
    description: str = "API учебных курсов"
    summary: str = "Course Service"
    version: str = "1.0.0"


class DatabaseSettings(BaseModel):
    engine: Literal["postgresql", "sqlite"] = "postgresql"
    sqlite_path: Path = Path("data/courses.sqlite3")
    backend: Literal["orm", "asyncpg"] = "orm"
    dsn: SecretStr = SecretStr("postgresql://postgres:postgres@localhost:5432/courses")
    min_pool_size: int = Field(default=1, ge=1)
    max_pool_size: int = Field(default=10, ge=1)
    command_timeout: float = Field(default=10, gt=0)
    log_sql: bool = False

    @property
    def server_settings(self) -> dict[str, str]:
        if not self.log_sql:
            return {}
        return {"log_statement": "all", "log_parameter_max_length": "0"}

    @field_validator("engine", mode="before")
    @classmethod
    def normalize_engine(cls, value: str) -> str:
        return value.lower()

    @property
    def sqlite_file(self) -> Path:
        return (ROOT / self.sqlite_path).resolve()

    @model_validator(mode="after")
    def validate_pool(self) -> Self:
        if self.min_pool_size > self.max_pool_size:
            raise ValueError("min_pool_size exceeds max_pool_size")
        return self


class AuthSettings(BaseModel):
    secret: SecretStr = SecretStr("")

    @field_validator("secret")
    @classmethod
    def validate_secret(cls, value: SecretStr) -> SecretStr:
        secret = value.get_secret_value()
        if secret and (len(secret.encode()) < 32 or secret.startswith("replace-with-")):
            raise ValueError("AUTH__SECRET must contain at least 32 random bytes")
        return value

    issuer: str | None = None
    audience: str | None = None


class CheckerSettings(BaseModel):
    url: str | None = None
    timeout: float = Field(default=5, gt=0)
    connect_timeout: float = Field(default=1, gt=0)
    read_timeout: float = Field(default=3, gt=0)
    write_timeout: float = Field(default=3, gt=0)
    pool_timeout: float = Field(default=1, gt=0)
    max_attempts: int = Field(default=1, ge=1, le=10)
    backoff: float = Field(default=0.1, ge=0)
    jitter: float = Field(default=0.1, ge=0)
    failure_threshold: int = Field(default=5, ge=1)
    recovery_timeout: float = Field(default=30, gt=0)
    concurrency: int = Field(default=5, ge=1)
    queue_timeout: float = Field(default=1, gt=0)
    retry_delay: float = Field(default=5, gt=0)
    webhook_secret: SecretStr = SecretStr("")
    webhook_tolerance: int = Field(default=300, gt=0)


class RedisSettings(BaseModel):
    url: SecretStr = SecretStr("")
    timeout: float = Field(default=1, gt=0)
    connections: int = Field(default=20, ge=2)
    cache_enabled: bool = True
    ttl: int = Field(default=60, gt=0)
    submission_limit: int = Field(default=20, gt=0)
    window: int = Field(default=60, gt=0)


class QueueSettings(BaseModel):
    url: SecretStr | None = None
    name: str = "checks"
    poll_interval: float = Field(default=5, gt=0)
    lease: float = Field(default=30, gt=0)
    max_deliveries: int = Field(default=3, ge=1, le=10)
    batch_size: int = Field(default=50, ge=1)
    concurrency: int = Field(default=5, ge=1)


class Settings(BaseSettings):
    redis: RedisSettings = RedisSettings()
    queue: QueueSettings = QueueSettings()
    app: AppSettings = AppSettings()
    database: DatabaseSettings = DatabaseSettings()
    auth: AuthSettings = AuthSettings()
    checker: CheckerSettings = CheckerSettings()
    cors_origins: list[str] = Field(default_factory=list)
    max_upload_bytes: int = Field(default=10 * 1024 * 1024, ge=1)
    log_level: str = "INFO"
    model_config = SettingsConfigDict(
        extra="ignore",
        hide_input_in_errors=True,
        env_file=ROOT / ".env",
        env_nested_delimiter="__",
        env_file_encoding="utf-8",
    )

    @property
    def broker_url(self) -> SecretStr:
        return self.queue.url if self.queue.url is not None else self.redis.url


@lru_cache
def get_settings() -> Settings:
    return Settings()
