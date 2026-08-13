"""Internal deterministic V5 resolution and progressive-learning API."""

from __future__ import annotations

from typing import Any

from agent_contracts import (
    CapabilityRequirement,
    CapabilityResolutionReport,
    DeriveCapabilityRequirementRequest,
    ResolveCapabilityRequirementRequest,
    V5ErrorResponse,
)
from algorithm_core import (
    CandidateAssessment,
    ResolutionRequest,
    resolve_requirement,
)
from algorithm_core import (
    derive_capability_requirement as derive_requirement,
)
from fastapi import APIRouter, HTTPException

router = APIRouter(tags=["v5"])
ERRORS: dict[int | str, dict[str, Any]] = {
    409: {"model": V5ErrorResponse},
    422: {"model": V5ErrorResponse},
}


@router.post(
    "/internal/v5/capability-requirements/derive",
    response_model=CapabilityRequirement,
    responses=ERRORS,
)
async def derive_capability_requirement(
    request: DeriveCapabilityRequirementRequest,
) -> CapabilityRequirement:
    body = request
    return derive_requirement(
        body.action_contract,
        workflow_revision_ref=body.workflow_revision_ref,
        stage_id=body.stage_id,
        non_functional_constraints=body.non_functional_constraints,
    )


@router.post(
    "/internal/v5/capability-requirements/{requirement_id}/resolve",
    response_model=CapabilityResolutionReport,
    responses=ERRORS,
)
async def resolve_capability_requirement(
    requirement_id: str, request: ResolveCapabilityRequirementRequest
) -> CapabilityResolutionReport:
    body = request
    if body.requirement.id != requirement_id:
        raise HTTPException(status_code=409, detail="requirement_id mismatch")
    return resolve_requirement(
        ResolutionRequest(
            requirement=body.requirement,
            assessments=tuple(
                CandidateAssessment(
                    capability_ref=item.capability_ref,
                    provider_ref=item.provider_ref,
                    binding_ref=item.binding_ref,
                    executor_ref=item.executor_ref,
                    input_adapter_ref=item.input_adapter_ref,
                    output_adapter_ref=item.output_adapter_ref,
                    prompt_ref=item.prompt_ref,
                    model_route_ref=item.model_route_ref,
                    compatibility_class=item.compatibility_class,
                    compatible=item.compatible,
                    policy_blocked=item.policy_blocked,
                    reasons=tuple(item.reasons),
                    reliability=item.reliability,
                    estimated_cost=item.estimated_cost,
                    estimated_latency_seconds=item.estimated_latency_seconds,
                )
                for item in body.assessments
            ),
            governance_policy_ref=body.governance_policy_ref,
            human_template_ref=body.human_template_ref,
            human_policy_blocked=body.human_policy_blocked,
            timeout_seconds=body.timeout_seconds,
            max_attempts=body.max_attempts,
            max_cost=body.max_cost,
        )
    )
