"""Snapshot-only automatic candidate loop with governed Human fallback."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import NAMESPACE_URL, uuid5

from agent_contracts import (
    ActionExecution,
    ActionExecutionPlan,
    ActionExecutionStatus,
    CapabilityDefinition,
    CapabilityProviderBinding,
    GovernanceDecision,
    Invocation,
    LockedProviderCandidate,
    LockedProviderExecutionRequest,
    LockedProviderExecutionResult,
    ProviderDefinition,
    ProviderExecutor,
    ResolutionOutcome,
    ResourceRefV5,
    V5ErrorCode,
    V5ErrorDetail,
    content_sha256,
    resource_content_sha256,
)

from runtime_api.v5_runtime.governance import (
    GovernanceContext,
    GovernanceEvaluator,
    reject_policy_blocked_binding,
)
from runtime_api.v5_runtime.state_machine import assert_transition


class ProviderInvoker(Protocol):
    async def invoke(
        self, request: LockedProviderExecutionRequest
    ) -> LockedProviderExecutionResult: ...


class AutomaticExecutionAudit(Protocol):
    async def record_decision(
        self, action: ActionExecution, decision: GovernanceDecision
    ) -> None: ...

    async def reserve_invocation(
        self,
        action: ActionExecution,
        decision: GovernanceDecision,
        invocation: Invocation,
        request: LockedProviderExecutionRequest,
    ) -> None: ...


@dataclass(frozen=True, slots=True)
class LockedExecutionResources:
    capability: CapabilityDefinition
    provider: ProviderDefinition
    binding: CapabilityProviderBinding
    executor: ProviderExecutor


@dataclass(frozen=True, slots=True)
class OutputValidation:
    accepted: bool
    standard_output: dict[str, object]
    errors: tuple[dict[str, object], ...] = ()


@dataclass(frozen=True, slots=True)
class AutomaticExecutionResult:
    action_execution: ActionExecution
    governance_decisions: tuple[GovernanceDecision, ...]
    invocations: tuple[Invocation, ...]
    requests: tuple[LockedProviderExecutionRequest, ...]
    human_fallback_required: bool


class AutomaticActionExecutor:
    def __init__(
        self,
        *,
        governance: GovernanceEvaluator,
        provider_client: ProviderInvoker,
        clock: Callable[[], datetime],
    ) -> None:
        self.governance = governance
        self.provider_client = provider_client
        self.clock = clock

    async def execute(
        self,
        action: ActionExecution,
        plan: ActionExecutionPlan,
        *,
        resolution_outcome: ResolutionOutcome,
        release_ref: ResourceRefV5,
        resources: dict[int, LockedExecutionResources],
        governance_context: Callable[[LockedProviderCandidate], GovernanceContext],
        validate_output: Callable[[dict[str, object]], OutputValidation],
        human_governance_allowed: bool,
        audit: AutomaticExecutionAudit | None = None,
        human_governance: Callable[[], GovernanceDecision] | None = None,
    ) -> AutomaticExecutionResult:
        reject_policy_blocked_binding(resolution_outcome)
        if action.status == "PENDING":
            action = _transition(action, "RESOLVING", self.clock())
        elif action.status not in {"RESOLVING", "RUNNING"}:
            raise ValueError("automatic Action is not resumable from its current state")
        decisions: list[GovernanceDecision] = []
        invocations: list[Invocation] = []
        requests: list[LockedProviderExecutionRequest] = []
        ordered = sorted(
            plan.candidates, key=lambda item: plan.fallback_order.index(item.ordinal)
        )
        running = action.status == "RUNNING"
        for candidate in ordered:
            decision = self.governance.evaluate(
                candidate, governance_context(candidate)
            )
            decisions.append(decision)
            if decision.outcome == "DENIED":
                if audit is not None:
                    await audit.record_decision(action, decision)
                continue
            if not running:
                action = _transition(action, "RUNNING", self.clock())
                running = True
            locked = resources.get(candidate.ordinal)
            if locked is None:
                raise ValueError(
                    f"Snapshot package has no resources for ordinal {candidate.ordinal}"
                )
            for attempt in range(1, candidate.max_attempts + 1):
                request = _request(
                    action,
                    plan,
                    candidate,
                    locked,
                    release_ref=release_ref,
                    attempt=attempt,
                )
                invocation = _pending_invocation(
                    request, decision, candidate, self.clock(), attempt=attempt
                )
                invocations.append(invocation)
                requests.append(request)
                if audit is not None:
                    await audit.reserve_invocation(
                        action, decision, invocation, request
                    )
                try:
                    result = await self.provider_client.invoke(request)
                except Exception as exc:
                    invocations[-1] = invocation.model_copy(
                        update={
                            "status": "FAILED",
                            "attempts": 1,
                            "error": V5ErrorDetail(
                                code=V5ErrorCode.CONFLICT,
                                message=str(exc) or type(exc).__name__,
                                retryable=True,
                            ),
                            "started_at": self.clock(),
                            "finished_at": self.clock(),
                        }
                    )
                    continue
                invocations[-1] = _completed_invocation(invocation, result)
                if result.status != "SUCCEEDED":
                    continue
                validation = validate_output(result.output)
                if not validation.accepted:
                    continue
                action = _transition(action, "VALIDATING", self.clock())
                action = _transition(
                    action,
                    "COMPLETED",
                    self.clock(),
                    standard_output=validation.standard_output,
                    validation_result={"accepted": True, "errors": []},
                )
                return AutomaticExecutionResult(
                    action_execution=action,
                    governance_decisions=tuple(decisions),
                    invocations=tuple(invocations),
                    requests=tuple(requests),
                    human_fallback_required=False,
                )
        human_fallback = plan.human_template_ref is not None and plan.strategy in {
            "AUTO_WITH_HUMAN_FALLBACK",
            "AGENT_WITH_HUMAN_FALLBACK",
            "HUMAN_ASSISTED",
        }
        if human_fallback and human_governance is not None:
            human_decision = human_governance()
            decisions.append(human_decision)
            if audit is not None:
                await audit.record_decision(action, human_decision)
            human_governance_allowed = human_decision.outcome == "ALLOWED"
        if human_fallback and human_governance_allowed:
            action = _transition(action, "WAITING_FOR_HUMAN", self.clock())
            return AutomaticExecutionResult(
                action_execution=action,
                governance_decisions=tuple(decisions),
                invocations=tuple(invocations),
                requests=tuple(requests),
                human_fallback_required=True,
            )
        error = V5ErrorDetail(
            code=(
                V5ErrorCode.POLICY_BLOCKED
                if human_fallback and not human_governance_allowed
                else V5ErrorCode.VALIDATION_FAILED
            ),
            message=(
                "Human fallback denied by governance"
                if human_fallback and not human_governance_allowed
                else "All Snapshot-locked candidates failed"
            ),
            retryable=False,
        )
        action = _transition(action, "FAILED", self.clock(), error=error)
        return AutomaticExecutionResult(
            action_execution=action,
            governance_decisions=tuple(decisions),
            invocations=tuple(invocations),
            requests=tuple(requests),
            human_fallback_required=False,
        )


def _request(
    action: ActionExecution,
    plan: ActionExecutionPlan,
    candidate: LockedProviderCandidate,
    resources: LockedExecutionResources,
    *,
    release_ref: ResourceRefV5,
    attempt: int,
) -> LockedProviderExecutionRequest:
    idempotency_key = (
        f"{action.run_id}:{action.id}:{candidate.ordinal}:{attempt}:"
        f"{action.snapshot_ref.content_sha256}"
    )
    invocation_id = uuid5(NAMESPACE_URL, f"v5:invocation:{idempotency_key}")
    draft = LockedProviderExecutionRequest.model_construct(
        workspace_id=action.workspace_id,
        run_id=action.run_id,
        action_execution_id=action.id,
        invocation_id=invocation_id,
        idempotency_key=idempotency_key,
        release_ref=release_ref,
        snapshot_ref=action.snapshot_ref,
        action_contract_ref=plan.action_contract_ref,
        capability=resources.capability,
        provider=resources.provider,
        binding=resources.binding,
        executor=resources.executor,
        candidate=candidate,
        input=action.input,
        request_sha256="0" * 64,
    )
    return LockedProviderExecutionRequest.model_validate(
        draft.model_copy(
            update={"request_sha256": resource_content_sha256(draft)}
        ).model_dump(mode="json")
    )


def _pending_invocation(
    request: LockedProviderExecutionRequest,
    decision: GovernanceDecision,
    candidate: LockedProviderCandidate,
    now: datetime,
    *,
    attempt: int,
) -> Invocation:
    return Invocation(
        id=request.invocation_id,
        action_execution_id=request.action_execution_id,
        candidate_ordinal=candidate.ordinal,
        attempt=attempt,
        provider_ref=candidate.provider_ref,
        executor_ref=candidate.executor_ref,
        governance_decision_id=decision.id,
        idempotency_key=request.idempotency_key,
        request_sha256=request.request_sha256,
        status="PENDING",
        attempts=0,
        available_at=now,
        input_sha256=content_sha256(request.input),
    )


def _completed_invocation(
    invocation: Invocation, result: LockedProviderExecutionResult
) -> Invocation:
    return invocation.model_copy(
        update={
            "status": result.status,
            "attempts": 1,
            "output_sha256": result.output_sha256,
            "result": result.model_dump(mode="json"),
            "error": result.error,
            "started_at": invocation.available_at,
            "finished_at": result.completed_at,
        }
    )


def _transition(
    action: ActionExecution,
    status: str,
    now: datetime,
    **updates: object,
) -> ActionExecution:
    target = ActionExecutionStatus(status)
    assert_transition(action.status, target)
    return action.model_copy(
        update={"status": target, "version": action.version + 1, "updated_at": now, **updates}
    )
