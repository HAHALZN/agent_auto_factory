from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from agent_contracts import InvokePackagedCapabilityRequest, PackagedCapabilityResult
from agent_sdk.auth import AuthenticationError, InternalTokenClaims, decode_internal_token
from agent_sdk.settings import get_settings
from fastapi import Depends, FastAPI, Header, HTTPException
from redis.asyncio import Redis

from capability_worker.executor_factory import create_deployment_provider_executor_registry
from capability_worker.v2 import PackagedCapabilityExecutor

settings = get_settings()
redis = Redis.from_url(settings.redis_url, decode_responses=True)
packaged_executor = PackagedCapabilityExecutor(
    create_deployment_provider_executor_registry(settings)
)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await redis.aclose()


app = FastAPI(
    title="Agent Auto Factory Capability Runtime",
    version="2.0.0",
    lifespan=lifespan,
)


def authenticate_internal(
    authorization: Annotated[str | None, Header()] = None,
) -> InternalTokenClaims:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing internal bearer token")
    try:
        return decode_internal_token(authorization.removeprefix("Bearer "), settings)
    except AuthenticationError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


@app.get("/internal/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "capability-runtime"}


@app.get("/internal/ready")
async def ready() -> dict[str, str]:
    try:
        if not await redis.ping():
            raise RuntimeError("redis ping failed")
    except Exception as exc:
        raise HTTPException(status_code=503, detail="capability runtime is not ready") from exc
    return {"status": "ready", "service": "capability-runtime"}


@app.post(
    "/internal/v2/package-invocations",
    response_model=PackagedCapabilityResult,
)
async def invoke_packaged_capability(
    request: InvokePackagedCapabilityRequest,
    claims: Annotated[InternalTokenClaims, Depends(authenticate_internal)],
) -> PackagedCapabilityResult:
    if str(claims.workspace_id) != request.workspace_id:
        raise HTTPException(status_code=403, detail="workspace claim does not match request")
    if str(claims.invocation_id) != request.invocation_id:
        raise HTTPException(status_code=403, detail="invocation claim does not match request")
    cache_key = f"agent-factory:v2-invocation:{request.workspace_id}:{request.invocation_id}"
    cached = await redis.get(cache_key)
    if cached:
        return PackagedCapabilityResult.model_validate_json(cached)
    result = await packaged_executor.invoke(request)
    await redis.set(cache_key, result.model_dump_json(), ex=86_400)
    return result
