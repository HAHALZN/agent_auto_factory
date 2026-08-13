from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from agent_contracts import (
    CapabilityGap,
    CapabilityResolutionReport,
    ExecutionBindingProposal,
    GapStatus,
    V5ErrorCode,
)
from agent_sdk.auth import Principal
from fastapi import APIRouter, Depends, Query

from control_api.dependencies import authenticated_principal, database
from control_api.v5_releases import V5ReleaseAPIError
from control_api.v5_resolution.gap_repository import CapabilityGapRepository
from control_api.v5_resolution.proposal_repository import ResolutionProposalRepository

router = APIRouter(prefix="/api/v5", tags=["v5-capability-gaps"])
Identity = Annotated[Principal, Depends(authenticated_principal)]


def _error(exc: Exception) -> V5ReleaseAPIError:
    if isinstance(exc, KeyError):
        return V5ReleaseAPIError(404, V5ErrorCode.NOT_FOUND, str(exc).strip("'"))
    message = str(exc)
    code = (
        V5ErrorCode.HASH_MISMATCH
        if "HASH_MISMATCH" in message
        else V5ErrorCode.IDEMPOTENCY_CONFLICT
        if "IDEMPOTENCY_CONFLICT" in message
        else V5ErrorCode.INVALID_STATE_TRANSITION
        if "STATE_TRANSITION" in message
        else V5ErrorCode.VALIDATION_FAILED
    )
    return V5ReleaseAPIError(409, code, message)


@router.post(
    "/workflow-build-candidates/{candidate_id}/resolution-proposals",
    response_model=list[ExecutionBindingProposal],
)
async def propose_resolutions(
    candidate_id: UUID,
    body: list[CapabilityResolutionReport],
    identity: Identity,
) -> list[ExecutionBindingProposal]:
    try:
        async with database.session(workspace_id=identity.workspace_id) as session:
            return await ResolutionProposalRepository(
                session, workspace_id=identity.workspace_id
            ).apply(candidate_id, body, actor_id=identity.user_id)
    except (KeyError, ValueError) as exc:
        raise _error(exc) from exc


@router.get("/capability-gaps", response_model=list[CapabilityGap])
async def list_capability_gaps(
    identity: Identity,
    status: GapStatus | None = None,
    priority: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"] | None = None,
    limit: int = Query(default=100, ge=1, le=500),
) -> list[CapabilityGap]:
    async with database.session(workspace_id=identity.workspace_id) as session:
        return await CapabilityGapRepository(
            session, workspace_id=identity.workspace_id
        ).list(status=status, priority=priority, limit=limit)


@router.get("/capability-gaps/{gap_id}", response_model=CapabilityGap)
async def get_capability_gap(gap_id: UUID, identity: Identity) -> CapabilityGap:
    try:
        async with database.session(workspace_id=identity.workspace_id) as session:
            return await CapabilityGapRepository(
                session, workspace_id=identity.workspace_id
            ).get(gap_id)
    except KeyError as exc:
        raise V5ReleaseAPIError(404, V5ErrorCode.NOT_FOUND, str(exc).strip("'")) from exc
