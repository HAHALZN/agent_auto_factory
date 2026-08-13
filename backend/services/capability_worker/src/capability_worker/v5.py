"""Snapshot-locked V5 Provider execution API."""

from __future__ import annotations

from typing import Annotated

from agent_contracts import (
    LockedProviderExecutionRequest,
    LockedProviderExecutionResult,
    V5ErrorCode,
    V5ErrorDetail,
    V5ErrorResponse,
)
from agent_sdk.auth import AuthenticationError, decode_internal_token
from fastapi import APIRouter, Header
from fastapi.responses import JSONResponse

from capability_worker.executor_factory import create_deployment_executor_registry
from capability_worker.shared import database, settings
from capability_worker.v5_worker.executor_registry import create_locked_executor_registry
from capability_worker.v5_worker.persistence import InvocationDeliveryRepository
from capability_worker.v5_worker.service import (
    LockedExecutionService,
    MemoryInvocationDelivery,
)

router = APIRouter(tags=["v5"])
persistence_enabled = True
executors = create_locked_executor_registry(create_deployment_executor_registry(settings))
memory_deliveries = MemoryInvocationDelivery()


class V5WorkerAPIError(Exception):
    def __init__(self, status_code: int, code: V5ErrorCode, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def worker_error_response(exc: V5WorkerAPIError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content=V5ErrorResponse(
            error=V5ErrorDetail(code=exc.code, message=exc.message)
        ).model_dump(mode="json"),
    )


def _identity(authorization: str | None, request: LockedProviderExecutionRequest) -> None:
    if authorization and authorization.startswith("Bearer "):
        try:
            claims = decode_internal_token(authorization.removeprefix("Bearer "), settings)
        except AuthenticationError as exc:
            raise V5WorkerAPIError(401, V5ErrorCode.FORBIDDEN, str(exc)) from exc
        if (
            claims.workspace_id != request.workspace_id
            or claims.invocation_id != request.invocation_id
        ):
            raise V5WorkerAPIError(
                403, V5ErrorCode.FORBIDDEN, "internal token scope mismatch"
            )
        return
    if settings.is_production:
        raise V5WorkerAPIError(
            401, V5ErrorCode.FORBIDDEN, "missing internal bearer token"
        )


def _translate(exc: Exception) -> V5WorkerAPIError:
    if isinstance(exc, KeyError):
        return V5WorkerAPIError(404, V5ErrorCode.NOT_FOUND, str(exc).strip("'"))
    message = str(exc)
    code = (
        V5ErrorCode.IDEMPOTENCY_CONFLICT
        if "IDEMPOTENCY_CONFLICT" in message
        else V5ErrorCode.FORBIDDEN
        if isinstance(exc, PermissionError)
        else V5ErrorCode.SNAPSHOT_MISMATCH
        if isinstance(exc, LookupError) or "locked" in message.lower()
        else V5ErrorCode.VALIDATION_FAILED
    )
    status_code = 403 if code is V5ErrorCode.FORBIDDEN else 409
    return V5WorkerAPIError(status_code, code, message)


@router.post(
    "/internal/v5/invocations",
    response_model=LockedProviderExecutionResult,
    responses={
        401: {"model": V5ErrorResponse},
        403: {"model": V5ErrorResponse},
        404: {"model": V5ErrorResponse},
        409: {"model": V5ErrorResponse},
    },
)
async def invoke_locked_provider(
    request: LockedProviderExecutionRequest,
    authorization: Annotated[str | None, Header()] = None,
) -> LockedProviderExecutionResult:
    _identity(authorization, request)
    try:
        if persistence_enabled:
            async with database.session(workspace_id=request.workspace_id) as session:
                return await LockedExecutionService(
                    executors,
                    InvocationDeliveryRepository(
                        session,
                        workspace_id=request.workspace_id,
                        worker_id="capability-worker",
                    ),
                ).execute(request)
        return await LockedExecutionService(executors, memory_deliveries).execute(request)
    except (KeyError, LookupError, PermissionError, TypeError, ValueError) as exc:
        raise _translate(exc) from exc
