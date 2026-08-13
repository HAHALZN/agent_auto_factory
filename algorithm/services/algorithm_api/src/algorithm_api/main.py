"""V5-only Algorithm API composition root."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from algorithm_api.database import AlgorithmDatabase
from algorithm_api.settings import get_algorithm_settings
from algorithm_api.v5 import router as v5_router
from algorithm_api.v5_authoring import AuthoringAPIError, authoring_error_response
from algorithm_api.v5_authoring import router as v5_authoring_router
from algorithm_api.v5_authoring_session_api import router as v5_authoring_session_router
from algorithm_api.v5_learning_api import router as v5_learning_router

ALGORITHM_MIGRATION_HEAD = "0010_v5_authoring_session"
FOUNDATION_COMMIT = "17f5d79266765bdc84a5d7f6011a23cf6560a576"

settings = get_algorithm_settings()
database = AlgorithmDatabase(settings.algorithm_database_url)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    try:
        yield
    finally:
        await database.dispose()


app = FastAPI(
    title="Agent Auto Factory Algorithm Orchestrator",
    version="5.0.0",
    lifespan=lifespan,
)
app.state.v5_database = database
app.state.v5_settings = settings
app.include_router(v5_authoring_router)
app.include_router(v5_authoring_session_router)
app.include_router(v5_learning_router)
app.include_router(v5_router)


@app.exception_handler(AuthoringAPIError)
async def handle_authoring_api_error(_: Request, exc: AuthoringAPIError) -> JSONResponse:
    return authoring_error_response(exc)


@app.get("/internal/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "algorithm-orchestrator"}


@app.get("/internal/ready")
async def ready() -> dict[str, str]:
    try:
        async with database.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(status_code=503, detail="algorithm database is not ready") from exc
    return {
        "status": "ready",
        "service": "algorithm-orchestrator",
        "foundation_commit": FOUNDATION_COMMIT,
        "migration_head": ALGORITHM_MIGRATION_HEAD,
    }
