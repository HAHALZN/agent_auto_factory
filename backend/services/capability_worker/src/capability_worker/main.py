from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from agent_contracts import CapabilityResult, InvocationEnvelope
from agent_sdk.artifacts import ArtifactObjectStore
from agent_sdk.auth import AuthenticationError, InternalTokenClaims, decode_internal_token
from agent_sdk.db.session import Database
from agent_sdk.secrets import create_secret_provider
from agent_sdk.settings import get_settings
from fastapi import Depends, FastAPI, Header, HTTPException, status
from redis.asyncio import Redis
from sqlalchemy import text

from capability_worker.executor_factory import create_deployment_executor_registry
from capability_worker.manager import InvocationManager, InvocationNotFound
from capability_worker.persistence import WorkerPersistence

settings = get_settings()
database = Database(settings.worker_database_url)
redis = Redis.from_url(settings.redis_url, decode_responses=True)
object_store = ArtifactObjectStore(settings)
manager = InvocationManager(
    executors=create_deployment_executor_registry(settings),
    observer=WorkerPersistence(
        database=database,
        redis=redis,
        object_store=object_store,
        secret_provider=create_secret_provider(settings),
    ),
)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await redis.aclose()
    await database.dispose()


app = FastAPI(
    title="Agent Auto Factory Capability Worker",
    version="1.0.0",
    lifespan=lifespan,
)


def authenticate_internal(
    authorization: Annotated[str | None, Header()] = None,
) -> InternalTokenClaims:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing internal bearer token")
    try:
        return decode_internal_token(authorization.removeprefix("Bearer "), get_settings())
    except AuthenticationError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


@app.get("/internal/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "capability-worker"}


@app.get("/internal/ready")
async def ready() -> dict[str, str]:
    try:
        async with database.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        if not await redis.ping():
            raise RuntimeError("redis ping failed")
        await asyncio.to_thread(object_store.ensure_bucket)
    except Exception as exc:
        raise HTTPException(status_code=503, detail="worker dependencies are not ready") from exc
    return {"status": "ready", "service": "capability-worker"}


@app.post(
    "/internal/v1/invocations",
    response_model=CapabilityResult,
    status_code=status.HTTP_202_ACCEPTED,
)
async def submit_invocation(
    envelope: InvocationEnvelope,
    claims: Annotated[InternalTokenClaims, Depends(authenticate_internal)],
) -> CapabilityResult:
    if str(claims.workspace_id) != envelope.workspace_id:
        raise HTTPException(status_code=403, detail="workspace claim does not match envelope")
    if str(claims.invocation_id) != envelope.invocation_id:
        raise HTTPException(status_code=403, detail="invocation claim does not match envelope")
    try:
        return await manager.submit(envelope)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@app.get("/internal/v1/invocations/{invocation_id}", response_model=CapabilityResult)
async def get_invocation(
    invocation_id: str,
    claims: Annotated[InternalTokenClaims, Depends(authenticate_internal)],
) -> CapabilityResult:
    if str(claims.invocation_id) != invocation_id:
        raise HTTPException(status_code=403, detail="token is scoped to another invocation")
    try:
        return await manager.get(invocation_id, workspace_id=claims.workspace_id)
    except InvocationNotFound as exc:
        raise HTTPException(status_code=404, detail="invocation not found") from exc


@app.post("/internal/v1/invocations/{invocation_id}/cancel", response_model=CapabilityResult)
async def cancel_invocation(
    invocation_id: str,
    claims: Annotated[InternalTokenClaims, Depends(authenticate_internal)],
) -> CapabilityResult:
    if str(claims.invocation_id) != invocation_id:
        raise HTTPException(status_code=403, detail="token is scoped to another invocation")
    try:
        return await manager.cancel(invocation_id, workspace_id=claims.workspace_id)
    except InvocationNotFound as exc:
        raise HTTPException(status_code=404, detail="invocation not found") from exc
