from __future__ import annotations

from typing import Annotated
from uuid import UUID

from agent_contracts.enums import Role
from agent_sdk.auth import (
    AuthenticationError,
    Principal,
    decode_local_token,
    decode_oidc_token,
)
from agent_sdk.db.models import Membership, User
from agent_sdk.db.session import Database
from agent_sdk.settings import get_settings
from fastapi import Cookie, Header, HTTPException
from redis.asyncio import Redis
from sqlalchemy import select

settings = get_settings()
database = Database(settings.builder_database_url)
task_database = Database(settings.task_database_url)
redis = Redis.from_url(settings.redis_url, decode_responses=True)


async def authenticated_principal(
    authorization: Annotated[str | None, Header()] = None,
    session_token: Annotated[
        str | None,
        Cookie(alias="agent_factory_session"),
    ] = None,
    session_workspace: Annotated[
        str | None,
        Cookie(alias="agent_factory_workspace"),
    ] = None,
    x_workspace_id: Annotated[str | None, Header(alias="X-Workspace-ID")] = None,
) -> Principal:
    token = (
        authorization.removeprefix("Bearer ")
        if authorization and authorization.startswith("Bearer ")
        else session_token
    )
    if not token:
        raise HTTPException(status_code=401, detail="missing bearer token or session cookie")
    try:
        claims = (
            decode_local_token(token, settings)
            if settings.auth_mode == "local"
            else await decode_oidc_token(token, settings)
        )
    except AuthenticationError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    try:
        selected_workspace = x_workspace_id or session_workspace
        workspace_id = (
            UUID(selected_workspace) if selected_workspace else claims.active_workspace_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="X-Workspace-ID must be a UUID") from exc
    if workspace_id is None:
        raise HTTPException(status_code=403, detail="token has no active workspace")
    async with database.session(workspace_id=workspace_id) as session:
        user = await session.scalar(
            select(User).where(User.issuer == claims.iss, User.subject == claims.sub)
        )
        if user is None:
            raise HTTPException(status_code=403, detail="authenticated user is not provisioned")
        membership = await session.scalar(
            select(Membership).where(
                Membership.workspace_id == workspace_id,
                Membership.user_id == user.id,
            )
        )
        if membership is None:
            raise HTTPException(status_code=403, detail="user is not a workspace member")
        try:
            roles = frozenset(Role(item) for item in membership.roles)
        except ValueError as exc:
            raise HTTPException(
                status_code=403,
                detail="membership contains an invalid role",
            ) from exc
        return Principal(
            subject=claims.sub,
            user_id=user.id,
            workspace_id=workspace_id,
            roles=roles,
        )
