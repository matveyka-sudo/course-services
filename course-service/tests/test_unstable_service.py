import asyncio
import re
import sys
from operator import attrgetter

import httpx
import pytest

from src.core.config import CheckerSettings
from src.core.exceptions import CheckerError
from src.infrastructure.http_client import HttpClient


@pytest.fixture
async def server():
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "uvicorn",
        "tests.unstable_service:app",
        "--host",
        "127.0.0.1",
        "--port",
        "0",
        "--no-access-log",
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(10):
            async for line in process.stderr:
                if match := re.search(rb"http://127\.0\.0\.1:\d+", line):
                    break
            else:
                pytest.fail("Uvicorn failed to start")
        yield match[0].decode(), process
    finally:
        if process.returncode is None:
            process.kill()
        await process.communicate()


async def test_real_http_responses(server):
    url, _ = server
    async with httpx.AsyncClient(trust_env=False) as client:
        http = HttpClient(client, CheckerSettings(failure_threshold=10))
        status = attrgetter("status_code")
        assert await http.request("GET", url, status) == 200
        for code in (400, 404, 429, 500, 503):
            with pytest.raises(CheckerError, match=str(code)) as error:
                await http.request("GET", f"{url}/?status_code={code}", status)
            assert error.value.retryable == (code in {429, 500, 503})
        for query in ("broken_content=true", "broken_stream=true", "bet_on_fail=1"):
            with pytest.raises(CheckerError) as error:
                await http.request("GET", f"{url}/?{query}", status)
            assert error.value.retryable


async def test_real_read_timeout(server):
    url, _ = server
    async with httpx.AsyncClient(trust_env=False) as client:
        http = HttpClient(client, CheckerSettings(read_timeout=0.1))
        with pytest.raises(CheckerError) as error:
            await http.request("GET", f"{url}/?delay=1", attrgetter("status_code"))
        assert isinstance(error.value.__cause__, httpx.ReadTimeout)


async def test_shutdown_and_unavailable_service(server):
    url, process = server
    async with httpx.AsyncClient(trust_env=False) as client:
        http = HttpClient(client, CheckerSettings())
        status = attrgetter("status_code")
        assert await http.request("GET", f"{url}/?shutdown=true", status) == 200
        await asyncio.wait_for(process.wait(), 5)
        with pytest.raises(CheckerError) as error:
            await http.request("GET", url, status)
        assert isinstance(error.value.__cause__, httpx.ConnectError)
