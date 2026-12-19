FROM python:3.14-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:0.11.3 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project

FROM python:3.14-slim
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN useradd --uid 10001 --create-home course && mkdir data && chown course:course data
COPY --from=builder /app/.venv .venv
COPY alembic.ini openapi.yaml log-config.yaml ./
COPY migrations migrations
COPY src src
USER course
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]
