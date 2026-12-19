import asyncio
import random
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from enum import StrEnum
from time import monotonic
from typing import Any

import httpx

from src.core.config import CheckerSettings
from src.core.exceptions import CheckerError

RETRY_STATUSES = {429, 500, 502, 503, 504}


def retry_after(value: str | None) -> float:
    if not value:
        return 0
    try:
        if value.isdecimal():
            return float(int(value))
        date = parsedate_to_datetime(value)
        return max(0, (date - datetime.now(UTC)).total_seconds())
    except ValueError, TypeError, OverflowError:
        return 0


class CircuitState(StrEnum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


class CircuitBreaker:
    def __init__(self, settings: CheckerSettings) -> None:
        self.settings = settings
        self.state = CircuitState.CLOSED
        self.failures = 0
        self.probe_at = 0.0
        self.generation = 0

    def ensure_available(self) -> None:
        if self.state == CircuitState.HALF_OPEN or (
            self.state == CircuitState.OPEN and monotonic() < self.probe_at
        ):
            raise CheckerError(
                "Circuit open", retry_after=max(0, self.probe_at - monotonic())
            )

    def enter(self) -> int:
        self.ensure_available()
        if self.state == CircuitState.OPEN:
            self.state = CircuitState.HALF_OPEN
        return self.generation

    def finish(self, generation: int, *, failed: bool) -> None:
        if generation != self.generation:
            return
        if not failed:
            self.failures = 0
            self.state = CircuitState.CLOSED
            return
        self.failures += 1
        if (
            self.state == CircuitState.HALF_OPEN
            or self.failures >= self.settings.failure_threshold
        ):
            self.state = CircuitState.OPEN
            self.probe_at = monotonic() + self.settings.recovery_timeout
            self.generation += 1


class HttpClient:
    def __init__(self, client: httpx.AsyncClient, settings: CheckerSettings) -> None:
        self.client = client
        self.settings = settings
        self.circuit = CircuitBreaker(settings)
        self.semaphore = asyncio.Semaphore(settings.concurrency)
        self.timeout = httpx.Timeout(
            connect=settings.connect_timeout,
            read=settings.read_timeout,
            write=settings.write_timeout,
            pool=settings.pool_timeout,
        )

    @asynccontextmanager
    async def _slot(self, deadline: float) -> AsyncIterator[None]:
        self.circuit.ensure_available()
        loop = asyncio.get_running_loop()
        wait_until = min(deadline, loop.time() + self.settings.queue_timeout)
        try:
            async with asyncio.timeout_at(wait_until):
                await self.semaphore.acquire()
        except TimeoutError as exc:
            raise CheckerError("Checker queue timeout") from exc
        try:
            if loop.time() >= deadline:
                raise CheckerError("Checker deadline exceeded")
            yield
        finally:
            self.semaphore.release()

    async def request[T](
        self,
        method: str,
        url: str,
        decode: Callable[[httpx.Response], T],
        *,
        headers: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
    ) -> T:
        try:
            request = self.client.build_request(
                method, url, headers=headers, json=json, timeout=self.timeout
            )
        except httpx.InvalidURL as exc:
            raise CheckerError("Invalid checker URL", retryable=False) from exc
        key = request.headers.get("Idempotency-Key", "").strip()
        safe = request.method in {"GET", "HEAD"} or bool(key)
        attempts = self.settings.max_attempts if safe else 1
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.settings.timeout
        attempt = 1
        while True:
            try:
                async with self._slot(deadline):
                    return await self._send(request, decode, deadline)
            except CheckerError as exc:
                if (
                    not exc.retryable
                    or attempt == attempts
                    or self.circuit.state != CircuitState.CLOSED
                ):
                    raise
                delay = self.settings.backoff * 2 ** (attempt - 1) + random.uniform(
                    0, self.settings.jitter
                )
                delay = max(delay, exc.retry_after)
                if loop.time() + delay >= deadline:
                    raise
            await asyncio.sleep(delay)
            attempt += 1

    async def _send[T](
        self,
        request: httpx.Request,
        decode: Callable[[httpx.Response], T],
        deadline: float,
    ) -> T:
        generation = self.circuit.enter()
        try:
            async with asyncio.timeout_at(deadline):
                response = await self.client.send(request)
            response.raise_for_status()
            result = decode(response)
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            transient = status in RETRY_STATUSES
            self.circuit.finish(generation, failed=transient)
            raise CheckerError(
                f"HTTP {status}",
                retryable=transient,
                retry_after=retry_after(exc.response.headers.get("Retry-After")),
            ) from exc
        except (httpx.RequestError, ValueError, TimeoutError) as exc:
            self.circuit.finish(generation, failed=True)
            raise CheckerError(f"Checker request failed: {type(exc).__name__}") from exc
        except asyncio.CancelledError:
            if self.circuit.state == CircuitState.HALF_OPEN:
                self.circuit.finish(generation, failed=True)
            raise
        self.circuit.finish(generation, failed=False)
        return result
