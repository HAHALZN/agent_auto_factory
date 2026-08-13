"""Out-of-band V5 Shadow evaluation with no business-state mutation path."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from agent_contracts import (
    ActionExecution,
    ActionExecutionPlan,
    GovernanceDecision,
    Invocation,
    LockedProviderCandidate,
    LockedProviderExecutionRequest,
    ResourceRefV5,
    content_sha256,
)

from runtime_api.v5_runtime.assisted import (
    _completed_invocation,
    _pending_invocation,
    _request,
)
from runtime_api.v5_runtime.automatic_execution import (
    AutomaticExecutionAudit,
    LockedExecutionResources,
    OutputValidation,
    ProviderInvoker,
)
from runtime_api.v5_runtime.governance import GovernanceContext, GovernanceEvaluator


@dataclass(frozen=True, slots=True)
class ShadowEvaluationReport:
    action_execution_id: str
    authoritative_output_sha256: str
    candidate_output_sha256: str | None
    contract_valid: bool
    exact_match: bool
    affected_business_result: bool
    governance_decisions: tuple[GovernanceDecision, ...]
    invocations: tuple[Invocation, ...]
    requests: tuple[LockedProviderExecutionRequest, ...]
    reason_codes: tuple[str, ...]
    content_sha256: str


class ShadowExecutor:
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

    async def evaluate(
        self,
        action: ActionExecution,
        plan: ActionExecutionPlan,
        *,
        authoritative_output: dict[str, object],
        release_ref: ResourceRefV5,
        resources: dict[int, LockedExecutionResources],
        governance_context: Callable[[LockedProviderCandidate], GovernanceContext],
        validate_output: Callable[[dict[str, object]], OutputValidation],
        audit: AutomaticExecutionAudit | None = None,
    ) -> ShadowEvaluationReport:
        if action.status != "COMPLETED" or action.standard_output != authoritative_output:
            raise ValueError("Shadow starts only after authoritative output is durable")
        decisions: list[GovernanceDecision] = []
        invocations: list[Invocation] = []
        requests: list[LockedProviderExecutionRequest] = []
        candidate_output: dict[str, object] | None = None
        contract_valid = False
        reasons: list[str] = []
        ordered = sorted(
            plan.candidates, key=lambda item: plan.fallback_order.index(item.ordinal)
        )
        for candidate in ordered:
            decision = self.governance.evaluate(candidate, governance_context(candidate))
            decisions.append(decision)
            if decision.outcome == "DENIED":
                reasons.extend(decision.reason_codes)
                if audit is not None:
                    await audit.record_decision(action, decision)
                continue
            locked = resources.get(candidate.ordinal)
            if locked is None:
                raise ValueError("Shadow Snapshot resource closure is incomplete")
            request = _request(
                action,
                plan,
                candidate,
                locked,
                release_ref=release_ref,
                attempt=1,
                purpose="shadow",
            )
            invocation = _pending_invocation(
                request, decision, candidate, self.clock(), attempt=1
            )
            requests.append(request)
            invocations.append(invocation)
            if audit is not None:
                await audit.reserve_invocation(action, decision, invocation, request)
            try:
                result = await self.provider_client.invoke(request)
            except Exception as exc:
                reasons.append(f"PROVIDER_ERROR:{type(exc).__name__}")
                continue
            invocations[-1] = _completed_invocation(invocation, result)
            if result.status != "SUCCEEDED":
                reasons.append("PROVIDER_FAILED")
                continue
            validation = validate_output(result.output)
            candidate_output = result.output
            contract_valid = validation.accepted
            if not contract_valid:
                reasons.append("CONTRACT_INVALID")
            break
        exact_match = candidate_output == authoritative_output
        payload = {
            "action_execution_id": str(action.id),
            "authoritative_output_sha256": content_sha256(authoritative_output),
            "candidate_output_sha256": (
                content_sha256(candidate_output) if candidate_output is not None else None
            ),
            "contract_valid": contract_valid,
            "exact_match": exact_match,
            "affected_business_result": False,
            "decision_hashes": [item.content_sha256 for item in decisions],
            "invocation_ids": [str(item.id) for item in invocations],
            "request_hashes": [item.request_sha256 for item in requests],
            "reason_codes": sorted(set(reasons)),
        }
        return ShadowEvaluationReport(
            action_execution_id=str(action.id),
            authoritative_output_sha256=content_sha256(authoritative_output),
            candidate_output_sha256=(
                content_sha256(candidate_output) if candidate_output is not None else None
            ),
            contract_valid=contract_valid,
            exact_match=exact_match,
            affected_business_result=False,
            governance_decisions=tuple(decisions),
            invocations=tuple(invocations),
            requests=tuple(requests),
            reason_codes=tuple(sorted(set(reasons))),
            content_sha256=content_sha256(payload),
        )
