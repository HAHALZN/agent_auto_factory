# syntax=docker/dockerfile:1.7
FROM python:3.11-slim-bookworm AS dependencies

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app
RUN python -m pip install --no-cache-dir uv

COPY pyproject.toml ./
COPY packages ./packages
COPY services ./services
RUN uv sync --all-packages --no-dev

FROM python:3.11-slim-bookworm AS runtime
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app
RUN addgroup --system app && adduser --system --ingroup app app
COPY --from=dependencies --chown=app:app /app/.venv /app/.venv
COPY --chown=app:app packages ./packages
COPY --chown=app:app services ./services
COPY --chown=app:app solutions ./solutions
COPY --chown=app:app schemas ./schemas
COPY --chown=app:app builtin_capabilities ./builtin_capabilities
COPY --chown=app:app migrations ./migrations
COPY --chown=app:app scripts ./scripts
COPY --chown=app:app alembic.ini ./alembic.ini
USER app
CMD ["uvicorn", "builder_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
