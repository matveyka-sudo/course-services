import hmac
import json
import os
import secrets
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx
import jwt

ROOT = Path(__file__).resolve().parents[2]
AUTH = secrets.token_hex(32)
WEBHOOK = secrets.token_hex(32)
PROJECT = f"courses-test-{uuid4().hex[:10]}"
PORT = os.environ.get("COURSE_PORT", "8000")
BASE_URL = f"http://127.0.0.1:{PORT}"


def compose(*args):
    return subprocess.check_output(
        [
            "docker",
            "compose",
            "--env-file",
            os.environ["COURSE_ENV_FILE"],
            "-p",
            PROJECT,
            "-f",
            "docker-compose.yml",
            "--profile",
            "demo",
            *args,
        ],
        cwd=ROOT,
        text=True,
    ).strip()


def headers(role, uid, key=None):
    claims = {"sub": str(uid), "role": role, "exp": int(time.time()) + 600}
    token = jwt.encode(claims, AUTH, algorithm="HS256")
    return {"Authorization": f"Bearer {token}", "Idempotency-Key": key or uuid4().hex}


def wait_for_check(client, submission_id, student_id=10):
    for _ in range(100):
        response = client.get(
            f"/submissions/{submission_id}", headers=headers("student", student_id)
        )
        if response.raise_for_status().json()["status"] == "COMPLETED":
            return
        time.sleep(0.2)
    raise AssertionError("Submission was not completed")


def webhook(client, submission_id):
    event = {
        "event": "submission.completed",
        "event_id": str(uuid4()),
        "submission_id": submission_id,
    }
    body = json.dumps(event).encode()
    timestamp = str(int(time.time()))
    signature = hmac.digest(
        WEBHOOK.encode(), timestamp.encode() + b"." + body, "sha256"
    ).hex()
    for _ in range(2):
        response = client.post(
            f"{BASE_URL}/webhooks/checker",
            content=body,
            headers={
                "X-Webhook-Signature": signature,
                "X-Webhook-Timestamp": timestamp,
            },
        )
        assert response.status_code == 204


def checker_calls():
    calls = compose(
        "exec",
        "-T",
        "tasks-worker",
        "python",
        "-c",
        "import httpx;print(httpx.get('http://checker:8001/calls').text)",
    )
    return json.loads(calls)


def scenario(client, engine):
    assert client.get("/courses").status_code == 401
    course = (
        client.post(
            "/courses",
            headers=headers("admin", 0),
            json={"title": engine, "professor_id": 1, "student_ids": [10, 11]},
        )
        .raise_for_status()
        .json()
    )
    path = f"/courses/{course['id']}"
    assert client.get(path, headers=headers("admin", 0)).json() == course
    assert (
        client.patch(
            path, headers=headers("professor", 2), json={"title": "Other"}
        ).status_code
        == 403
    )
    task = (
        client.post(
            "/assignments",
            headers=headers("professor", 1),
            json={"course_id": course["id"], "title": "Task"},
        )
        .raise_for_status()
        .json()
    )
    body = {"assignment_id": task["id"], "solution": "ok"}
    student = headers("student", 10)
    submission = (
        client.post("/submissions", headers=student, json=body)
        .raise_for_status()
        .json()
    )
    assert client.post("/submissions", headers=student, json=body).json() == submission
    assert (
        client.post(
            "/submissions", headers=student, json={**body, "solution": "different"}
        ).status_code
        == 409
    )
    limited = client.post("/submissions", headers=student, json=body)
    assert limited.status_code == 429 and int(limited.headers["Retry-After"]) > 0
    wait_for_check(client, submission["id"])
    assert checker_calls()[submission["id"]] == 2
    review = f"/submissions/{submission['id']}/review"
    client.post(
        review, headers=headers("professor", 1), json={"grade": 91}
    ).raise_for_status()
    assert client.get(review, headers=student).json()["grade"] == 91
    assert client.get(review, headers=headers("student", 11)).status_code == 403
    webhook(client, submission["id"])
    return path, body


def start(env, engine):
    env.write_text(
        f"DATABASE__ENGINE={engine}\nAUTH__SECRET={AUTH}\nCHECKER__WEBHOOK_SECRET={WEBHOOK}\n"
        "CHECKER__URL=http://checker:8001/check\nCHECKER__MAX_ATTEMPTS=1\n"
        "CHECKER__RETRY_DELAY=0.25\nQUEUE__POLL_INTERVAL=0.5\nREDIS__SUBMISSION_LIMIT=3\n"
    )
    services = ["cache", "tasks-broker", "checker", "tasks-worker", "course-service"]
    if engine == "postgresql":
        services.append("postgres")
    compose("up", "--no-build", "--wait", "--wait-timeout", "90", *services)
    assert compose("exec", "-T", "course-service", "id", "-u") != "0"
    containers = compose("ps", "-q").splitlines()
    for container in containers:
        ports = subprocess.check_output(
            [
                "docker",
                "inspect",
                "--format",
                "{{json .NetworkSettings.Ports}}",
                container,
            ],
            text=True,
        )
        for port, bindings in json.loads(ports).items():
            if bindings:
                assert port == "8000/tcp" and all(
                    b["HostPort"] == PORT for b in bindings
                )


def main():
    with (
        TemporaryDirectory() as directory,
        httpx.Client(
            base_url=f"{BASE_URL}/api/v1", trust_env=False, timeout=10
        ) as client,
    ):
        env = Path(directory) / "test.env"
        os.environ["COURSE_ENV_FILE"] = str(env)
        try:
            start(env, "postgresql")
            pg_path, pg_body = scenario(client, "postgresql")
            print("OK  PostgreSQL: курс, задание, сдача, проверка и оценка")
            compose("stop", "tasks-worker")
            queued = (
                client.post(
                    "/submissions", headers=headers("student", 11), json=pg_body
                )
                .raise_for_status()
                .json()
            )
            queue = compose(
                "exec",
                "-T",
                "tasks-broker",
                "redis-cli",
                "--scan",
                "--pattern",
                "*:checks",
            )
            assert queue.endswith(":checks")
            assert (
                compose("exec", "-T", "tasks-broker", "redis-cli", "llen", queue) == "1"
            )
            assert compose("exec", "-T", "cache", "redis-cli", "exists", queue) == "0"
            print("OK  Задача осталась в брокере при остановке воркера")
            compose("stop", "postgres")
            start(env, "sqlite")
            assert client.get(pg_path, headers=headers("admin", 0)).status_code == 404
            sqlite_path, body = scenario(client, "sqlite")
            assert queued["id"] not in checker_calls()
            print("OK  SQLite работает при остановленном PostgreSQL")
            compose("restart", "course-service")
            compose("up", "--wait", "--no-build", "course-service")
            assert (
                client.get(sqlite_path, headers=headers("student", 10)).json()["title"]
                == "sqlite"
            )
            compose("stop", "cache")
            assert (
                client.get(sqlite_path, headers=headers("admin", 0)).status_code == 200
            )
            uncached = (
                client.post("/submissions", headers=headers("student", 11), json=body)
                .raise_for_status()
                .json()
            )
            wait_for_check(client, uncached["id"], 11)
            print("OK  Проверка работает при остановленном кеше")
            compose("up", "--wait", "--no-build", "cache")
            compose("stop", "tasks-worker", "tasks-broker")
            assert (
                client.get(sqlite_path, headers=headers("admin", 0)).status_code == 200
            )
            assert compose(
                "exec", "-T", "cache", "redis-cli", "--scan", "--pattern", "*:course:*"
            )
            assert not compose(
                "exec", "-T", "cache", "redis-cli", "--scan", "--pattern", "*:checks"
            )
            pending = (
                client.post("/submissions", headers=headers("student", 11), json=body)
                .raise_for_status()
                .json()
            )
            compose("start", "tasks-broker", "tasks-worker")
            wait_for_check(client, pending["id"], 11)
            print("OK  Задача выполнена после восстановления брокера и воркера")
            start(env, "postgresql")
            wait_for_check(client, queued["id"], 11)
            assert (
                client.get(pg_path, headers=headers("student", 10)).json()["title"]
                == "postgresql"
            )
            assert (
                client.get(sqlite_path, headers=headers("admin", 0)).status_code == 404
            )
            print("OK  Возврат на PostgreSQL сохранил курс и ожидающую задачу")
        except Exception:
            print(
                compose(
                    "logs",
                    "--tail",
                    "30",
                    "migrate",
                    "tasks-worker",
                    "course-service",
                    "checker",
                )
            )
            raise
        finally:
            compose("down", "-v", "--timeout", "3")
    print("Системный тест пройден")


if __name__ == "__main__":
    main()
