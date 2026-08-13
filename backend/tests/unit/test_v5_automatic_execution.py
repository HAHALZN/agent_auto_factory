from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from agent_contracts import (
    ActionExecution,
    ActionExecutionPlan,
    LockedProviderExecutionRequest,
    LockedProviderExecutionResult,
    ResourceRefV5,
    V5ErrorCode,
    V5ErrorDetail,
)
from runtime_api.v5_runtime.automatic_execution import (
    AutomaticActionExecutor,
    LockedExecutionResources,
    OutputValidation,
)
from runtime_api.v5_runtime.governance import (
    GovernanceBlocked,
    GovernanceContext,
    GovernanceEvaluator,
)

ROOT = Path(__file__).resolve().parents[3]
NOW = datetime(2026, 8, 12, tzinfo=UTC)


def _locked():
    envelope = json.loads(
        (ROOT / "contracts/fixtures/v5/foundation/locked-provider-execution.v5.json").read_text()
    )
    return (
        LockedProviderExecutionRequest.model_validate(envelope["request"]),
        LockedProviderExecutionResult.model_validate(envelope["result"]),
    )


class ResultInvoker:
    def __init__(self, results: list[LockedProviderExecutionResult]) -> None:
        self.results = results
        self.requests: list[LockedProviderExecutionRequest] = []

    async def invoke(
        self, request: LockedProviderExecutionRequest
    ) -> LockedProviderExecutionResult:
        self.requests.append(request)
        result = self.results.pop(0)
        return result.model_copy(
            update={
                "invocation_id": request.invocation_id,
                "idempotency_key": request.idempotency_key,
            }
        )


def _action(request: LockedProviderExecutionRequest) -> ActionExecution:
    return ActionExecution(
        id=request.action_execution_id,
        workspace_id=request.workspace_id,
        run_id=request.run_id,
        stage_id="review",
        action_id="review_submission",
        snapshot_ref=request.snapshot_ref,
        strategy="AUTO_WITH_HUMAN_FALLBACK",
        status="PENDING",
        version=1,
        attempt=1,
        input=request.input,
        created_at=NOW,
        updated_at=NOW,
    )


def _plan(request: LockedProviderExecutionRequest) -> ActionExecutionPlan:
    return ActionExecutionPlan(
        stage_id="review",
        action_id="review_submission",
        action_contract_ref=request.action_contract_ref,
        execution_binding_ref=ResourceRefV5(
            id="binding.execution.review", version=1, content_sha256="e" * 64
        ),
        strategy="AUTO_WITH_HUMAN_FALLBACK",
        resolution_outcome="EXACT_MATCH",
        candidates=[request.candidate],
        human_template_ref=ResourceRefV5(
            id="human.template.review", version=1, content_sha256="f" * 64
        ),
        fallback_order=[request.candidate.ordinal],
        action_validator_refs=[
            ResourceRefV5(id="validator.action", version=1, content_sha256="1" * 64)
        ],
        stage_validator_refs=[
            ResourceRefV5(id="validator.stage", version=1, content_sha256="2" * 64)
        ],
    )


def _context(
    request: LockedProviderExecutionRequest, *, permission: bool = True
) -> GovernanceContext:
    return GovernanceContext(
        workspace_id=request.workspace_id,
        run_id=request.run_id,
        action_execution_id=request.action_execution_id,
        actor_permissions=frozenset({"execute"}) if permission else frozenset(),
        required_permission="execute",
        data_classification="INTERNAL",
        external_transfer=False,
        external_transfer_allowed=True,
        risk_tags=frozenset(),
        prohibited_risk_tags=frozenset(),
        estimated_cost=0,
        remaining_budget=10,
        provider_healthy=True,
        provider_health_version="health-1",
        tenant_policy_allowed=True,
        tenant_policy_version="policy-1",
        emergency_suspended=False,
        input_fields=tuple(request.input),
        decided_at=NOW,
    )


def _resources(request: LockedProviderExecutionRequest):
    return {
        request.candidate.ordinal: LockedExecutionResources(
            capability=request.capability,
            provider=request.provider,
            binding=request.binding,
            executor=request.executor,
        )
    }


@pytest.mark.asyncio
async def test_automatic_success_completes_with_exact_locked_refs() -> None:
    request, success = _locked()
    invoker = ResultInvoker([success])
    executor = AutomaticActionExecutor(
        governance=GovernanceEvaluator(), provider_client=invoker, clock=lambda: NOW
    )
    result = await executor.execute(
        _action(request),
        _plan(request),
        resolution_outcome="EXACT_MATCH",
        release_ref=request.release_ref,
        resources=_resources(request),
        governance_context=lambda _: _context(request),
        validate_output=lambda output: OutputValidation(True, output),
        human_governance_allowed=True,
    )
    assert result.action_execution.status == "COMPLETED"
    assert result.action_execution.standard_output == success.output
    assert result.invocations[0].provider_ref == request.candidate.provider_ref
    assert invoker.requests[0].executor == request.executor


@pytest.mark.asyncio
async def test_auto_failure_uses_only_locked_human_fallback() -> None:
    request, success = _locked()
    failed = success.model_copy(
        update={
            "status": "FAILED",
            "output": {},
            "output_sha256": None,
            "error": V5ErrorDetail(
                code=V5ErrorCode.CONFLICT, message="provider failed", retryable=True
            ),
        }
    )
    invoker = ResultInvoker([failed])
    result = await AutomaticActionExecutor(
        governance=GovernanceEvaluator(), provider_client=invoker, clock=lambda: NOW
    ).execute(
        _action(request),
        _plan(request),
        resolution_outcome="EXACT_MATCH",
        release_ref=request.release_ref,
        resources=_resources(request),
        governance_context=lambda _: _context(request),
        validate_output=lambda output: OutputValidation(True, output),
        human_governance_allowed=True,
    )
    assert result.action_execution.status == "WAITING_FOR_HUMAN"
    assert result.human_fallback_required is True
    assert [item.provider_ref.id for item in result.invocations] == [
        request.provider.id
    ]


@pytest.mark.asyncio
async def test_human_fallback_is_also_governed() -> None:
    request, success = _locked()
    result = await AutomaticActionExecutor(
        governance=GovernanceEvaluator(),
        provider_client=ResultInvoker([success]),
        clock=lambda: NOW,
    ).execute(
        _action(request),
        _plan(request),
        resolution_outcome="EXACT_MATCH",
        release_ref=request.release_ref,
        resources=_resources(request),
        governance_context=lambda _: _context(request, permission=False),
        validate_output=lambda output: OutputValidation(True, output),
        human_governance_allowed=False,
    )
    assert result.action_execution.status == "FAILED"
    assert result.action_execution.error is not None
    assert result.action_execution.error.code == "POLICY_BLOCKED"
    assert result.invocations == ()


@pytest.mark.asyncio
async def test_policy_blocked_binding_stops_before_candidate_iteration() -> None:
    request, success = _locked()
    invoker = ResultInvoker([success])
    with pytest.raises(GovernanceBlocked):
        await AutomaticActionExecutor(
            governance=GovernanceEvaluator(),
            provider_client=invoker,
            clock=lambda: NOW,
        ).execute(
            _action(request),
            _plan(request),
            resolution_outcome="POLICY_BLOCKED",
            release_ref=request.release_ref,
            resources=_resources(request),
            governance_context=lambda _: _context(request),
            validate_output=lambda output: OutputValidation(True, output),
            human_governance_allowed=True,
        )
    assert invoker.requests == []
