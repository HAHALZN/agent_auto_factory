"""Governed suggestion-only execution for HUMAN_ASSISTED Actions."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from uuid import NAMESPACE_URL, uuid5

from agent_contracts import (
    ActionExecution,
    ActionExecutionPlan,
    GovernanceDecision,
    Invocation,
    LockedProviderCandidate,
    LockedProviderExecutionRequest,
    LockedProviderExecutionResult,
    ResourceRefV5,
    V5ErrorCode,
    V5ErrorDetail,
    content_sha256,
    resource_content_sha256,
)

from runtime_api.v5_runtime.automatic_execution import (
    AutomaticExecutionAudit,
    LockedExecutionResources,
    OutputValidation,
    ProviderInvoker,
)
from runtime_api.v5_runtime.governance import GovernanceContext, GovernanceEvaluator


@dataclass(frozen=True, slots=True)
class AssistedSuggestionResult:
    assistance: dict[str, object]
    governance_decisions: tuple[GovernanceDecision, ...]
    invocations: tuple[Invocation, ...]
    requests: tuple[LockedProviderExecutionRequest, ...]


class AssistedSuggestionExecutor:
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
        release_ref: ResourceRefV5,
        resources: dict[int, LockedExecutionResources],
        governance_context: Callable[[LockedProviderCandidate], GovernanceContext],
        validate_output: Callable[[dict[str, object]], OutputValidation],
        audit: AutomaticExecutionAudit | None = None,
    ) -> AssistedSuggestionResult:
        if plan.strategy != "HUMAN_ASSISTED":
            raise ValueError("Assisted executor requires HUMAN_ASSISTED strategy")
        if action.status != "WAITING_FOR_HUMAN":
            raise ValueError("Assisted executor cannot own or complete the Action")
        decisions: list[GovernanceDecision] = []
        invocations: list[Invocation] = []
        requests: list[LockedProviderExecutionRequest] = []
        ordered = sorted(
            plan.candidates, key=lambda item: plan.fallback_order.index(item.ordinal)
        )
        denied = 0
        for candidate in ordered:
            decision = self.governance.evaluate(candidate, governance_context(candidate))
            decisions.append(decision)
            if decision.outcome == "DENIED":
                denied += 1
                if audit is not None:
                    await audit.record_decision(action, decision)
                continue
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
                    purpose="assisted",
                )
                invocation = _pending_invocation(
                    request, decision, candidate, self.clock(), attempt=attempt
                )
                requests.append(request)
                invocations.append(invocation)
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
                return AssistedSuggestionResult(
                    assistance={
                        "status": "READY",
                        "responsible_party": "HUMAN",
                        "suggestion": validation.standard_output,
                        "provider_ref": candidate.provider_ref.model_dump(mode="json"),
                        "binding_ref": plan.execution_binding_ref.model_dump(mode="json"),
                        "candidate_ordinal": candidate.ordinal,
                        "request_sha256": request.request_sha256,
                        "generated_at": result.completed_at.isoformat(),
                    },
                    governance_decisions=tuple(decisions),
                    invocations=tuple(invocations),
                    requests=tuple(requests),
                )
        return AssistedSuggestionResult(
            assistance={
                "status": "POLICY_BLOCKED" if denied == len(ordered) else "UNAVAILABLE",
                "responsible_party": "HUMAN",
                "suggestion": None,
                "generated_at": self.clock().isoformat(),
            },
            governance_decisions=tuple(decisions),
            invocations=tuple(invocations),
            requests=tuple(requests),
        )


def _request(
    action: ActionExecution,
    plan: ActionExecutionPlan,
    candidate: LockedProviderCandidate,
    resources: LockedExecutionResources,
    *,
    release_ref: ResourceRefV5,
    attempt: int,
    purpose: str,
) -> LockedProviderExecutionRequest:
    idempotency_key = (
        f"{purpose}:{action.run_id}:{action.id}:{candidate.ordinal}:{attempt}:"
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
