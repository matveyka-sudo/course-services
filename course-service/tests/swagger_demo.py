import hmac
import os
import time
from pathlib import Path
from uuid import UUID

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from redis.asyncio import Redis
from redis.exceptions import RedisError

from src.core.config import get_settings
from src.core.logging import configure_logging
from src.web.app import create_app
from src.web.routers.webhooks import CheckerEvent
from src.web.schemas.users import Role, User
from tests.token import issue_token

if os.getenv("COURSE_APP") != "tests.swagger_demo:app":
    raise RuntimeError("Demo Swagger is disabled")

settings = get_settings()
settings.database.log_sql = True
configure_logging(settings.log_level)
app = create_app(settings, docs_url=None)
assets = Path(__file__).parent / "swagger"
users = {Role.ADMIN: 0, Role.PROFESSOR: 1, Role.STUDENT: 10}
login_file = Path("/tmp/swagger-login")
session_lifetime = 8 * 60 * 60
secret = settings.auth.secret.get_secret_value()
if not secret:
    raise RuntimeError("Set AUTH__SECRET for the demo")
session_key = hmac.digest(secret.encode(), b"course-demo-session", "sha256")


@app.get("/docs", include_in_schema=False)
async def docs(request: Request):
    if request.url.hostname == "localhost":
        return RedirectResponse(str(request.url.replace(hostname="127.0.0.1")))
    return FileResponse(
        assets / "index.html",
        headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"},
    )


@app.get("/docs/{asset}", include_in_schema=False)
async def static_file(asset: str):
    if asset == "demo.js":
        return FileResponse(assets / asset)
    if asset in {"swagger-ui-bundle.js", "swagger-ui.css"}:
        return FileResponse(assets / "vendor" / asset)
    raise HTTPException(404)


async def local_session(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    if request.url.hostname not in {"127.0.0.1", "localhost"} or request.headers.get(
        "origin"
    ) != str(request.base_url).rstrip("/"):
        raise HTTPException(403)
    code = request.headers.get("X-Demo-Login", "")
    if code and code.isascii() and login_file.exists():
        if time.time() - login_file.stat().st_mtime < 120 and hmac.compare_digest(
            code, login_file.read_text().strip()
        ):
            login_file.unlink()
            session = jwt.encode(
                {"exp": int(time.time()) + session_lifetime},
                session_key,
                algorithm="HS256",
            )
            response.set_cookie(
                "course_demo",
                session,
                httponly=True,
                samesite="strict",
                path="/demo",
                max_age=session_lifetime,
            )
            return
    cookie = request.cookies.get("course_demo", "")
    try:
        jwt.decode(
            cookie, session_key, algorithms=["HS256"], options={"require": ["exp"]}
        )
    except jwt.InvalidTokenError as exc:
        raise HTTPException(401, "Откройте demo.command для входа") from exc


demo = APIRouter(
    prefix="/demo", include_in_schema=False, dependencies=[Depends(local_session)]
)


@demo.post("/token/{role}")
async def token(role: Role):
    return {"token": issue_token(User(role=role, id=users[role]))}


@demo.post("/status/{submission_id}")
async def status(submission_id: UUID):
    queue = app.state.queue
    waiting = calls = None
    if queue:
        try:
            async with Redis.from_url(
                settings.broker_url.get_secret_value(),
                socket_timeout=1,
                socket_connect_timeout=1,
            ) as redis:
                waiting = await redis.llen(queue.broker.queue_name)
        except RedisError:
            pass
    try:
        async with httpx.AsyncClient(timeout=2) as client:
            result = await client.get("http://checker:8001/calls")
            calls = result.raise_for_status().json().get(str(submission_id), 0)
    except httpx.HTTPError:
        pass
    return {"waiting": waiting, "calls": calls}


@demo.post("/signature")
async def signature(event: CheckerEvent):
    key = settings.checker.webhook_secret.get_secret_value()
    if not key:
        raise HTTPException(503)
    body = event.model_dump_json()
    timestamp = str(int(time.time()))
    digest = hmac.digest(key.encode(), f"{timestamp}.{body}".encode(), "sha256")
    return {
        "body": body,
        "headers": {
            "X-Webhook-Timestamp": timestamp,
            "X-Webhook-Signature": digest.hex(),
        },
    }


app.include_router(demo)
