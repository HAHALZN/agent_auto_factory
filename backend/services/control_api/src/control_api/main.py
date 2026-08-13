"""V5 Control API composition root.

The two V2 authentication endpoints are platform-level compatibility paths.  All
product authoring, build, registry, release, learning, task, and runtime routes
are exposed exclusively under ``/api/v5``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from agent_contracts import LocalTokenRequest, LocalTokenResponse
from agent_sdk.auth import issue_local_token
from agent_sdk.db.models import Membership, User
from agent_sdk.idempotency import RedisIdempotencyMiddleware
from fastapi import FastAPI, HTTPException, Response
from sqlalchemy import select, text

from control_api.dependencies import database, redis, settings
from control_api.v5_authoring_proxy import router as v5_authoring_router
from control_api.v5_authoring_session_proxy import router as v5_authoring_session_router
from control_api.v5_learning_proxy import router as v5_learning_router
from control_api.v5_registry.api import router as v5_registry_router
from control_api.v5_releases import V5ReleaseAPIError, release_error_response
from control_api.v5_releases import router as v5_releases_router
from control_api.v5_resolution.api import router as v5_resolution_router

CONTROL_MIGRATION_HEAD = "0027_v5_foundation"
FOUNDATION_COMMIT = "17f5d79266765bdc84a5d7f6011a23cf6560a576"


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    try:
        yield
    finally:
        await redis.aclose()
        await database.dispose()


app = FastAPI(
    title="Agent Auto Factory Control API",
    version="5.0.0",
    lifespan=lifespan,
)

app.include_router(v5_releases_router)
app.include_router(v5_authoring_router)
app.include_router(v5_authoring_session_router)
app.include_router(v5_registry_router)
app.include_router(v5_resolution_router)
app.include_router(v5_learning_router)
app.add_middleware(
    RedisIdempotencyMiddleware,
    redis=redis,
    service="control-api",
    excluded_paths={"/api/v2/auth/local-token", "/api/v2/auth/logout"},
)


@app.exception_handler(V5ReleaseAPIError)
async def handle_v5_release_error(_, exc: V5ReleaseAPIError):  # type: ignore[no-untyped-def]
    return release_error_response(exc)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "control-api"}


@app.get("/ready")
async def ready() -> dict[str, str]:
    async with database.session() as session:
        await session.execute(text("SELECT 1"))
    return {
        "status": "ready",
        "service": "control-api",
        "foundation_commit": FOUNDATION_COMMIT,
        "migration_head": CONTROL_MIGRATION_HEAD,
    }


@app.post("/api/v2/auth/local-token", response_model=LocalTokenResponse)
async def local_token(request: LocalTokenRequest, response: Response) -> LocalTokenResponse:
    if settings.is_production or settings.auth_mode != "local":
        raise HTTPException(status_code=404, detail="local authentication is disabled")
    try:
        workspace_id = UUID(request.workspace_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="workspace_id must be a UUID") from exc
    async with database.session(workspace_id=workspace_id) as session:
        user = await session.scalar(
            select(User).where(
                User.issuer == settings.jwt_issuer,
                User.subject == request.subject,
            )
        )
        if user is None:
            raise HTTPException(status_code=403, detail="local user is not provisioned")
        membership = await session.scalar(
            select(Membership).where(
                Membership.workspace_id == workspace_id,
                Membership.user_id == user.id,
            )
        )
        if membership is None:
            raise HTTPException(status_code=403, detail="local user is not a workspace member")
    expires_in = 3_600
    token = issue_local_token(
        subject=request.subject,
        workspace_id=workspace_id,
        settings=settings,
        ttl_seconds=expires_in,
    )
    response.set_cookie(
        "agent_factory_session",
        token,
        max_age=expires_in,
        httponly=True,
        secure=settings.is_production,
        samesite="strict",
        path="/",
    )
    response.set_cookie(
        "agent_factory_workspace",
        str(workspace_id),
        max_age=expires_in,
        httponly=True,
        secure=settings.is_production,
        samesite="strict",
        path="/",
    )
    return LocalTokenResponse(access_token=token, expires_in=expires_in)


@app.post("/api/v2/auth/logout", status_code=204)
async def logout(response: Response) -> None:
    response.delete_cookie("agent_factory_session", path="/")
    response.delete_cookie("agent_factory_workspace", path="/")
