#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$PATH:/usr/local/bin:/opt/homebrew/bin"

if [[ $# -eq 0 ]]; then
    set -- postgres
    echo "PostgreSQL · Выполни запрос в Swagger, чтобы увидеть SQL."
elif [[ "$1" == all ]]; then
    shift
fi

echo "Ctrl+C завершает просмотр. Контейнеры продолжат работу."
exec docker compose logs --tail=30 --follow "$@"
