ARG PYTHON_BASE_IMAGE=python:3.11-slim-bookworm

FROM ${PYTHON_BASE_IMAGE} AS dependencies

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app
RUN python -m pip install --no-cache-dir uv

COPY pyproject.toml uv.lock ./
COPY contracts ./contracts
COPY backend ./backend
COPY algorithm ./algorithm
RUN uv sync --all-packages --no-dev

FROM ${PYTHON_BASE_IMAGE} AS runtime
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app
RUN addgroup --system app && adduser --system --ingroup app app
COPY --from=dependencies --chown=app:app /app/.venv /app/.venv
COPY --chown=app:app contracts ./contracts
COPY --chown=app:app backend ./backend
COPY --chown=app:app algorithm ./algorithm
COPY --chown=app:app alembic.ini ./alembic.ini
USER app
CMD ["uvicorn", "control_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
