#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$PATH:/usr/local/bin:/opt/homebrew/bin:/Library/Frameworks/Python.framework/Versions/3.14/bin"

init_env() {
    if [[ -f .env ]]; then
        echo "Используется существующий $PWD/.env"
        return
    fi
    umask 077
    set -C
    {
        echo "COMPOSE_PROJECT_NAME=course-demo"
        echo "COMPOSE_PROFILES=demo"
        echo "COURSE_APP=tests.swagger_demo:app"
        echo "COURSE_ENV_FILE=./.env"
        if [[ -f .demo/.env ]]; then
            grep -E '^(POSTGRES_PASSWORD|AUTH__SECRET|CHECKER__WEBHOOK_SECRET)=' .demo/.env
        else
            echo "POSTGRES_PASSWORD=$(openssl rand -hex 24)"
            echo "AUTH__SECRET=$(openssl rand -hex 32)"
            echo "CHECKER__WEBHOOK_SECRET=$(openssl rand -hex 32)"
        fi
        echo "CHECKER__URL=http://checker:8001/check"
        echo "CHECKER__MAX_ATTEMPTS=1"
        echo "CHECKER__RETRY_DELAY=1"
        echo "QUEUE__POLL_INTERVAL=1"
        grep -Ev '^(DATABASE__DSN|REDIS__URL|QUEUE__URL|AUTH__SECRET|CHECKER__WEBHOOK_SECRET|CHECKER__URL|CHECKER__MAX_ATTEMPTS|CHECKER__RETRY_DELAY|QUEUE__POLL_INTERVAL)=' course-service/.env.example
    } > .env
    echo "Настройки Docker созданы в $PWD/.env"
}

swagger_asset() {
    local file="course-service/tests/swagger/vendor/$1"
    if [[ -f "$file" ]] && [[ "$(shasum -a 256 "$file" | cut -d' ' -f1)" == "$2" ]]; then
        return
    fi
    mkdir -p "$(dirname "$file")"
    curl -fsSL --max-time 40 "https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.36.0/$1" -o "$file.part"
    echo "$2  $file.part" | shasum -a 256 --check
    mv "$file.part" "$file"
}

open_swagger() {
    local url=http://127.0.0.1:8000/docs
    echo "Swagger $url"
    if grep -qx 'COURSE_APP=tests.swagger_demo:app' .env; then
        swagger_asset swagger-ui-bundle.js b164c5a22535e40dae08c00271674a67e437ec195098c55fcedf8ffac7ac3c88
        swagger_asset swagger-ui.css 7eb9f5a125e4bc9b3f0b71869b66d1a3d7c501f972f53d44ef91c2ae6c5bda5e
        local code
        code=$(openssl rand -hex 32)
        printf '%s' "$code" | docker compose exec -T course-service sh -c 'umask 077; cat > /tmp/swagger-login'
        url="$url#login=$code"
    fi
    open "$url"
}

case "${1:-start}" in
    init)
        init_env
        ;;
    local)
        shift
        if [[ $# -eq 0 ]]; then
            set -- up --wait postgres cache tasks-broker
        fi
        local_env=course-service/.env
        [[ -f $local_env ]] || local_env=course-service/.env.example
        docker compose -p course-service --env-file "$local_env" \
            -f docker-compose.yml -f - "$@" <<'YAML'
services:
  postgres:
    image: postgres:17
    ports: ["127.0.0.1:5432:5432"]
  cache:
    ports: ["127.0.0.1:6379:6379"]
  tasks-broker:
    ports: ["127.0.0.1:6380:6379"]
volumes:
  postgres-data:
    name: course-service_postgres_data
YAML
        ;;
    restart)
        init_env
        docker info >/dev/null 2>&1 || docker desktop start --timeout 120
        set -x
        docker compose down
        docker compose config --services
        docker compose up --build --wait
        docker compose ps -a
        set +x
        open_swagger
        ./demo.command test
        ;;
    swagger)
        open_swagger
        ;;
    start|build)
        init_env
        docker info >/dev/null 2>&1 || docker desktop start --timeout 120
        docker compose up --build --wait --wait-timeout 120
        open_swagger
        echo "Логи БД — ./logs.command"
        echo "Логи всех сервисов — ./logs.command all"
        echo "Остановить — ./demo.command stop"
        ;;
    admin|professor|student)
        case "$1" in
            admin) id=0 ;;
            professor) id=1 ;;
            student) id=10 ;;
        esac
        docker compose exec -T course-service python - "$1" "$id" < course-service/tests/token.py
        ;;
    test)
        curl -fsS --max-time 10 http://127.0.0.1:8000/service
        echo
        docker compose exec -T cache redis-cli ping
        docker compose exec -T tasks-broker redis-cli ping
        docker compose ps --status running --services | grep -x tasks-worker
        echo "Основной API работает на 8000. Запускаю системный тест на 18000."
        COMPOSE_PROGRESS=quiet COURSE_PORT=18000 uv run --directory course-service --frozen python -u -m tests.e2e
        ;;
    stop|ps|logs)
        docker compose "$@"
        ;;
    *)
        echo "Usage: ./demo.command [init|start|build|restart|swagger|test|local|admin|professor|student|stop|ps|logs]" >&2
        exit 1
        ;;
esac
