# Production multi-stage image for FROSTLINE FastAPI backend (AWS App Runner / ECS / Docker)
FROM python:3.12-slim AS builder

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy

RUN pip install --no-cache-dir uv==0.6.14

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY alembic.ini ./
COPY alembic ./alembic
COPY src ./src
RUN uv sync --frozen --no-dev

FROM python:3.12-slim AS runtime

WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    FROSTLINE_ENV=production

RUN groupadd --system frostline && useradd --system --gid frostline frostline

COPY --from=builder --chown=frostline:frostline /app/.venv /app/.venv
COPY --from=builder --chown=frostline:frostline /app/src /app/src
COPY --from=builder --chown=frostline:frostline /app/alembic /app/alembic
COPY --from=builder --chown=frostline:frostline /app/alembic.ini /app/alembic.ini

USER frostline
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)" || exit 1

CMD ["uvicorn", "frostline.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", "--proxy-headers"]
