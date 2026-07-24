"""The narrow public API served by a release-pinned Agent container."""

from __future__ import annotations

import os
import sys
from contextlib import asynccontextmanager
from pathlib import PurePosixPath
from typing import Annotated, AsyncIterator
from uuid import UUID
from zipfile import BadZipFile, ZipFile

import yaml
from agent_contracts import Role, RunStatus, SolutionLock, SolutionManifest, content_sha256
from agent_contracts.base import JsonObject, StrictModel
from agent_contracts.runtime import CreateRunRequest
from fastapi import Depends, FastAPI, Header, HTTPException, Response, status
from pydantic import Field

from runtime_api.dependencies import authenticated_principal, database, redis, settings
from runtime_api.queue import EventNotifier, RedisRunQueue
from runtime_api.repository import RuntimeRepository
from runtime_api.service import RuntimeService, run_view


class ChatRequest(StrictModel):
    message: str = Field(min_length=1, max_length=20_000)
    thread_id: str | None = None
    entrypoint: str = Field(default="main", min_length=1, max_length=100)
    input: JsonObject = Field(default_factory=dict)


class ChatResponse(StrictModel):
    thread_id: str
    run_id: str
    status: RunStatus
    trace_url: str


def _setting(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} must be configured for a deployed Agent")
    return value


DEPLOYMENT_WORKSPACE_ID = os.environ.get("DEPLOYMENT_WORKSPACE_ID", "")
DEPLOYMENT_SOLUTION_ID = os.environ.get("DEPLOYMENT_SOLUTION_ID", "")
DEPLOYMENT_SOLUTION_VERSION = os.environ.get("DEPLOYMENT_SOLUTION_VERSION", "")
run_queue = RedisRunQueue(redis)
event_notifier = EventNotifier(redis)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await redis.aclose()
    await database.dispose()


app = FastAPI(title="Deployed Agent API", version="1.0.0", lifespan=lifespan)


def verify_release(path: str) -> None:
    try:
        with ZipFile(path) as archive:
            names = set(archive.namelist())
            required = {"solution.yaml", "solution.lock.json", "build-provenance.json"}
            if not required.issubset(names):
                raise ValueError("release archive is missing required solution files")
            if any(PurePosixPath(name).is_absolute() or ".." in PurePosixPath(name).parts for name in names):
                raise ValueError("release archive contains an unsafe file name")
            manifest = SolutionManifest.model_validate(yaml.safe_load(archive.read("solution.yaml")))
            lock = SolutionLock.model_validate_json(archive.read("solution.lock.json"))
    except (BadZipFile, OSError, ValueError, yaml.YAMLError) as exc:
        raise ValueError(f"invalid Agent release archive: {exc}") from exc
    if lock.solution_id != manifest.id or lock.solution_version != manifest.version:
        raise ValueError("release solution lock does not match its manifest")
    if lock.manifest_sha256 != content_sha256(manifest):
        raise ValueError("release manifest hash does not match its solution lock")


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {
        "status": "ok",
        "solution_id": _setting("DEPLOYMENT_SOLUTION_ID"),
        "version": _setting("DEPLOYMENT_SOLUTION_VERSION"),
    }


@app.get("/v1/agent")
async def agent_info() -> dict[str, str]:
    return {
        "solution_id": _setting("DEPLOYMENT_SOLUTION_ID"),
        "solution_version": _setting("DEPLOYMENT_SOLUTION_VERSION"),
        "deployment_id": _setting("DEPLOYMENT_ID"),
    }


@app.post("/v1/chat", response_model=ChatResponse, status_code=status.HTTP_202_ACCEPTED)
async def chat(
    request: ChatRequest,
    response: Response,
    principal: Annotated[object, Depends(authenticated_principal)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ChatResponse:
    from agent_sdk.auth import Principal

    if not isinstance(principal, Principal):
        raise HTTPException(status_code=500, detail="invalid authenticated principal")
    if str(principal.workspace_id) != _setting("DEPLOYMENT_WORKSPACE_ID"):
        raise HTTPException(status_code=403, detail="token workspace cannot access this Agent")
    if not (principal.roles & {Role.OPERATOR, Role.BUSINESS_DESIGNER}):
        raise HTTPException(status_code=403, detail="caller cannot run this Agent")
    if not idempotency_key or len(idempotency_key) > 255:
        raise HTTPException(status_code=400, detail="a valid Idempotency-Key header is required")
    try:
        thread_id = UUID(request.thread_id) if request.thread_id else None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="thread_id must be a UUID") from exc
    run_input = dict(request.input)
    run_input["message"] = request.message
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = RuntimeRepository(session, principal)
        if thread_id is None:
            thread = await repository.create_thread(title=request.message[:120])
        else:
            thread = await repository.require_thread(thread_id)
        run, event, created = await RuntimeService(
            repository,
            require_clinical_approval=settings.is_production,
            run_timeout_seconds=settings.default_run_timeout_seconds,
        ).create_run(
            CreateRunRequest(
                thread_id=str(thread.id),
                solution_id=_setting("DEPLOYMENT_SOLUTION_ID"),
                solution_version=_setting("DEPLOYMENT_SOLUTION_VERSION"),
                entrypoint=request.entrypoint,
                input=run_input,
            ),
            idempotency_key=idempotency_key,
        )
    if created:
        await run_queue.enqueue(workspace_id=principal.workspace_id, run_id=run.id)
        if event is not None:
            await event_notifier.notify(run.id, event.seq)
    else:
        response.status_code = status.HTTP_200_OK
    return ChatResponse(
        thread_id=str(run.thread_id),
        run_id=str(run.id),
        status=RunStatus(run.status),
        trace_url=f"/v1/runs/{run.id}",
    )


@app.get("/v1/runs/{run_id}")
async def get_run(
    run_id: UUID,
    principal: Annotated[object, Depends(authenticated_principal)],
) -> dict[str, object]:
    from agent_sdk.auth import Principal

    if not isinstance(principal, Principal):
        raise HTTPException(status_code=500, detail="invalid authenticated principal")
    if str(principal.workspace_id) != _setting("DEPLOYMENT_WORKSPACE_ID"):
        raise HTTPException(status_code=403, detail="token workspace cannot access this Agent")
    async with database.session(workspace_id=principal.workspace_id) as session:
        run = await RuntimeRepository(session, principal).require_run(run_id)
        if (
            run.solution_id != _setting("DEPLOYMENT_SOLUTION_ID")
            or run.solution_version != _setting("DEPLOYMENT_SOLUTION_VERSION")
        ):
            raise HTTPException(status_code=404, detail="run does not belong to this Agent")
        return run_view(run).model_dump(mode="json")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "verify":
        verify_release(sys.argv[2])
        raise SystemExit(0)
    raise SystemExit("usage: python -m runtime_api.deployed verify <release.zip>")
