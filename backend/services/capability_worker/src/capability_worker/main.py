"""V5-only locked Provider worker composition root."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from capability_worker.shared import database
from capability_worker.v5 import V5WorkerAPIError, worker_error_response
from capability_worker.v5 import router as v5_router

CONTROL_MIGRATION_HEAD = "0027_v5_foundation"
FOUNDATION_COMMIT = "17f5d79266765bdc84a5d7f6011a23cf6560a576"


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    try:
        yield
    finally:
        await database.dispose()


app = FastAPI(
    title="Agent Auto Factory Capability Runtime",
    version="5.0.0",
    lifespan=lifespan,
)
app.include_router(v5_router)


@app.exception_handler(V5WorkerAPIError)
async def handle_v5_worker_error(_: Request, exc: V5WorkerAPIError) -> JSONResponse:
    return worker_error_response(exc)


@app.get("/internal/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "capability-runtime"}


@app.get("/internal/ready")
async def ready() -> dict[str, str]:
    try:
        async with database.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(status_code=503, detail="capability database is not ready") from exc
    return {
        "status": "ready",
        "service": "capability-runtime",
        "foundation_commit": FOUNDATION_COMMIT,
        "migration_head": CONTROL_MIGRATION_HEAD,
    }
