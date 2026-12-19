import logging
from uuid import UUID, uuid4

from pydantic import ValidationError
from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError

from src.core.config import Settings
from src.core.exceptions import ServiceError
from src.infrastructure.orm.database import database_namespace
from src.web.schemas.courses import Course
from src.web.schemas.users import User

logger = logging.getLogger(__name__)

READ = """
if redis.call('HSETNX', KEYS[1], 'version', ARGV[1]) == 1 then
    redis.call('EXPIRE', KEYS[1], ARGV[2])
end
return redis.call('HMGET', KEYS[1], 'version', ARGV[3])
"""

WRITE = """
if redis.call('HGET', KEYS[1], 'version') == ARGV[1] then
    redis.call('HSET', KEYS[1], ARGV[2], ARGV[3])
    return 1
end
return 0
"""

LIMIT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
if count > tonumber(ARGV[2]) then return redis.call('TTL', KEYS[1]) end
return -1
"""


class RedisStore:
    def __init__(self, settings: Settings) -> None:
        self.config = settings.redis
        self.prefix = database_namespace(settings.database)
        self.client = Redis.from_url(
            self.config.url.get_secret_value(),
            socket_connect_timeout=self.config.timeout,
            socket_timeout=self.config.timeout,
            max_connections=self.config.connections,
            retry=Retry(NoBackoff(), 0),
            decode_responses=True,
        )

    def course_key(self, course_id: UUID) -> str:
        return f"{self.prefix}:course:{course_id}"

    async def read(
        self, course_id: UUID, user: User
    ) -> tuple[str | None, Course | None]:
        if not self.config.cache_enabled:
            return None, None
        try:
            version, data = await self.client.eval(
                READ,
                1,
                self.course_key(course_id),
                uuid4().hex,
                self.config.ttl,
                f"{user.role}:{user.id}",
            )
            return version, Course.model_validate_json(data) if data else None
        except RedisError, ValidationError:
            logger.warning("Course cache read failed")
            return None, None

    async def write(self, version: str, course: Course, user: User) -> bool | None:
        try:
            stored = await self.client.eval(
                WRITE,
                1,
                self.course_key(course.id),
                version,
                f"{user.role}:{user.id}",
                course.model_dump_json(),
            )
            return bool(stored)
        except RedisError:
            logger.warning("Course cache write failed")
            return None

    async def invalidate(self, course_id: UUID) -> None:
        try:
            await self.client.delete(self.course_key(course_id))
        except RedisError:
            logger.warning("Course cache invalidation failed for %s", course_id)

    async def limit_submission(self, user_id: int) -> None:
        try:
            retry = await self.client.eval(
                LIMIT,
                1,
                f"{self.prefix}:create_submission:{user_id}",
                self.config.window,
                self.config.submission_limit,
            )
        except RedisError:
            logger.warning("Limiter unavailable, allowing submission")
            return
        if retry >= 0:
            raise ServiceError(
                429, "RATE_LIMITED", "Слишком много запросов", retry_after=max(1, retry)
            )
