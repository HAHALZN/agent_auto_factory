"""Durable orchestration for Snapshot-only automatic V5 Actions."""

from __future__ import annotations

from datetime import UTC, datetime
from functools import partial
from uuid import UUID

from agent_contracts import (
    ActionExecution,
    ActionExecutionPlan,
    DataClassification,
    ExecutionPlanSnapshot,
    GovernanceDecision,
    Invocation,
    LockedProviderCandidate,
    LockedProviderExecutionRequest,
    LockedProviderExecutionResult,
    ResourceRefV5,
)
from agent_sdk.auth import issue_internal_token
from agent_sdk.db.session import Database
from agent_sdk.db.v5_models import ProviderDefinitionRecord, ProviderExecutorRecord
from agent_sdk.settings import Settings
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from runtime_api.v5_runtime.assisted import AssistedSuggestionExecutor
from runtime_api.v5_runtime.automatic_execution import (
    AutomaticActionExecutor,
    AutomaticExecutionAudit,
    LockedExecutionResources,
    OutputValidation,
)
from runtime_api.v5_runtime.governance import GovernanceContext, GovernanceEvaluator
from runtime_api.v5_runtime.persistence import V5RuntimeRepository
from runtime_api.v5_runtime.provider_client import HttpLockedProviderTransport
from runtime_api.v5_runtime.validators import validate_action


class WorkerProviderInvoker:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def invoke(
        self, request: LockedProviderExecutionRequest
    ) -> LockedProviderExecutionResult:
        token = issue_internal_token(
            subject="runtime-api",
            workspace_id=request.workspace_id,
            settings=self.settings,
            invocation_id=request.invocation_id,
        )
        return await HttpLockedProviderTransport(
            base_url=self.settings.capability_worker_base_url,
            bearer_token=token,
            timeout_seconds=float(request.candidate.timeout_seconds),
        ).send(request)


class PersistentAutomaticAudit(AutomaticExecutionAudit):
    def __init__(
        self,
        database: Database,
        *,
        workspace_id: UUID,
        run_id: UUID,
    ) -> None:
        self.database = database
        self.workspace_id = workspace_id
        self.run_id = run_id

    async def record_decision(
        self, action: ActionExecution, decision: GovernanceDecision
    ) -> None:
        await self._persist(action, decision)

    async def reserve_invocation(
        self,
        action: ActionExecution,
        decision: GovernanceDecision,
        invocation: Invocation,
        request: LockedProviderExecutionRequest,
    ) -> None:
        await self._persist(
            action,
            decision,
            invocation=invocation,
            request=request.model_dump(mode="json"),
        )

    async def _persist(
        self,
        action: ActionExecution,
        decision: GovernanceDecision,
        *,
        invocation: Invocation | None = None,
        request: dict[str, object] | None = None,
    ) -> None:
        async with self.database.session(workspace_id=self.workspace_id) as session:
            repository = V5RuntimeRepository(
                session, workspace_id=self.workspace_id
            )
            engine = await repository.load(self.run_id, for_update=True)
            engine.record_automatic_attempt(
                self.run_id,
                action=action,
                decision=decision,
                invocation=invocation,
                request=request,
            )
            await repository.persist(engine, self.run_id)


class PersistentAutomaticRuntime:
    def __init__(self, database: Database, settings: Settings) -> None:
        self.database = database
        self.settings = settings

    async def drive(
        self,
        *,
        workspace_id: UUID,
        run_id: UUID,
        actor_permissions: frozenset[str],
    ) -> None:
        """Drive each ready automatic Action; Human waits and terminal Runs return."""

        while True:
            async with self.database.session(workspace_id=workspace_id) as session:
                repository = V5RuntimeRepository(session, workspace_id=workspace_id)
                engine = await repository.load(run_id)
                assisted = engine.pending_assisted_action(run_id)
                pending = engine.pending_automatic_action(run_id)
                if assisted is None and pending is None:
                    return
                if assisted is not None:
                    action, plan, assisted_task = assisted
                else:
                    assert pending is not None
                    action, plan = pending
                    assisted_task = None
                snapshot = engine.snapshots[run_id]
                resources = {
                    item.candidate_ordinal: LockedExecutionResources(
                        capability=item.capability,
                        provider=item.provider,
                        binding=item.binding,
                        executor=item.executor,
                    )
                    for item in snapshot.locked_provider_resources
                    if item.stage_id == action.stage_id
                    and item.action_id == action.action_id
                }
                operational = await _operational_state(
                    session,
                    workspace_id=workspace_id,
                    candidates=plan.candidates,
                )
                release_ref = engine.require_run(run_id).release_ref

            contexts = {
                candidate.ordinal: _context(
                    snapshot,
                    action,
                    candidate,
                    resources[candidate.ordinal],
                    actor_permissions=actor_permissions,
                    operational=operational[candidate.ordinal],
                )
                for candidate in plan.candidates
            }
            audit = PersistentAutomaticAudit(
                self.database,
                workspace_id=workspace_id,
                run_id=run_id,
            )
            if assisted_task is not None:
                suggestion = await AssistedSuggestionExecutor(
                    governance=GovernanceEvaluator(),
                    provider_client=WorkerProviderInvoker(self.settings),
                    clock=lambda: datetime.now(UTC),
                ).execute(
                    action,
                    plan,
                    release_ref=release_ref,
                    resources=resources,
                    governance_context=partial(_select_context, contexts),
                    validate_output=partial(_validate, snapshot, plan),
                    audit=audit,
                )
                async with self.database.session(workspace_id=workspace_id) as session:
                    repository = V5RuntimeRepository(
                        session, workspace_id=workspace_id
                    )
                    engine = await repository.load(run_id, for_update=True)
                    engine.apply_assisted_suggestion(
                        run_id,
                        task_id=assisted_task.id,
                        assistance=suggestion.assistance,
                        decisions=suggestion.governance_decisions,
                        invocations=suggestion.invocations,
                        requests=tuple(
                            request.model_dump(mode="json")
                            for request in suggestion.requests
                        ),
                    )
                    await repository.persist(engine, run_id)
                continue
            human_candidate = _human_candidate(plan.candidates, plan.human_template_ref)
            human_context = (
                _human_context(
                    action,
                    human_candidate,
                    actor_permissions=actor_permissions,
                )
                if human_candidate is not None
                else None
            )
            human_governance = None
            if human_candidate is not None and human_context is not None:
                human_governance = partial(
                    _evaluate_governance, human_candidate, human_context
                )
            result = await AutomaticActionExecutor(
                governance=GovernanceEvaluator(),
                provider_client=WorkerProviderInvoker(self.settings),
                clock=lambda: datetime.now(UTC),
            ).execute(
                action,
                plan,
                resolution_outcome=plan.resolution_outcome,
                release_ref=release_ref,
                resources=resources,
                governance_context=partial(_select_context, contexts),
                validate_output=partial(_validate, snapshot, plan),
                human_governance_allowed=False,
                audit=audit,
                human_governance=human_governance,
            )
            async with self.database.session(workspace_id=workspace_id) as session:
                repository = V5RuntimeRepository(session, workspace_id=workspace_id)
                engine = await repository.load(run_id, for_update=True)
                run = engine.apply_automatic_result(
                    run_id,
                    action=result.action_execution,
                    decisions=result.governance_decisions,
                    invocations=result.invocations,
                    requests=tuple(
                        request.model_dump(mode="json")
                        for request in result.requests
                    ),
                    human_fallback_required=result.human_fallback_required,
                )
                await repository.persist(engine, run_id)
                if run.status in {
                    "WAITING_FOR_HUMAN",
                    "COMPLETED",
                    "FAILED",
                    "CANCELLED",
                }:
                    return


async def _operational_state(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    candidates: list[LockedProviderCandidate],
) -> dict[int, tuple[bool, str]]:
    # The exact logical ids and versions come from the Snapshot; this is a health
    # lookup, never Provider discovery or scoring.
    result: dict[int, tuple[bool, str]] = {}
    for candidate in candidates:
        provider = await session.scalar(
            select(ProviderDefinitionRecord).where(
                ProviderDefinitionRecord.workspace_id == workspace_id,
                ProviderDefinitionRecord.provider_key == candidate.provider_ref.id,
                ProviderDefinitionRecord.version == candidate.provider_ref.version,
                ProviderDefinitionRecord.content_sha256
                == candidate.provider_ref.content_sha256,
            )
        )
        executor = await session.scalar(
            select(ProviderExecutorRecord).where(
                ProviderExecutorRecord.workspace_id == workspace_id,
                ProviderExecutorRecord.executor_key == candidate.executor_ref.id,
                ProviderExecutorRecord.version == candidate.executor_ref.version,
                ProviderExecutorRecord.content_sha256
                == candidate.executor_ref.content_sha256,
            )
        )
        statuses = (
            str(provider.status) if provider is not None else "MISSING",
            str(executor.status) if executor is not None else "MISSING",
        )
        healthy = statuses[0] == "ACTIVE" and statuses[1] == "ACTIVE"
        result[candidate.ordinal] = (healthy, "/".join(statuses))
    return result


def _context(
    snapshot: ExecutionPlanSnapshot,
    action: ActionExecution,
    candidate: LockedProviderCandidate,
    resources: LockedExecutionResources,
    *,
    actor_permissions: frozenset[str],
    operational: tuple[bool, str],
) -> GovernanceContext:
    stage = next(
        item for item in snapshot.workflow_topology.stages if item.id == action.stage_id
    )
    contract = next(
        item.contract for item in stage.flow.actions if item.id == action.action_id
    )
    external = resources.provider.kind in {"HTTP", "MODEL", "AGENT"}
    transfer_allowed = (
        not external
        or contract.data_classification in {"PUBLIC", "INTERNAL"}
        or resources.provider.implementation.get("external_transfer_approved") is True
    )
    return GovernanceContext(
        workspace_id=action.workspace_id,
        run_id=action.run_id,
        action_execution_id=action.id,
        actor_permissions=actor_permissions,
        required_permission="provider.invoke",
        data_classification=contract.data_classification,
        external_transfer=external,
        external_transfer_allowed=transfer_allowed,
        risk_tags=frozenset(contract.risk_tags),
        prohibited_risk_tags=frozenset(
            str(item)
            for item in resources.provider.implementation.get(
                "prohibited_risk_tags", []
            )
        ),
        estimated_cost=float(candidate.max_cost or 0),
        remaining_budget=float(candidate.max_cost or 0),
        provider_healthy=operational[0],
        provider_health_version=operational[1],
        tenant_policy_allowed=True,
        tenant_policy_version=candidate.governance_policy_ref.content_sha256,
        emergency_suspended="SUSPENDED" in operational[1],
        input_fields=tuple(action.input),
        decided_at=action.created_at,
    )


def _human_candidate(
    candidates: list[LockedProviderCandidate],
    human_template_ref: ResourceRefV5 | None,
) -> LockedProviderCandidate | None:
    if human_template_ref is None:
        return None
    source = candidates[0]
    return LockedProviderCandidate(
        ordinal=max(item.ordinal for item in candidates) + 1,
        provider_ref=human_template_ref,
        executor_ref=ResourceRefV5(
            id="human.task-center", version=1, content_sha256="c" * 64
        ),
        governance_policy_ref=source.governance_policy_ref,
        timeout_seconds=source.timeout_seconds,
        max_attempts=1,
    )


def _human_context(
    action: ActionExecution,
    candidate: LockedProviderCandidate,
    *,
    actor_permissions: frozenset[str],
) -> GovernanceContext:
    return GovernanceContext(
        workspace_id=action.workspace_id,
        run_id=action.run_id,
        action_execution_id=action.id,
        actor_permissions=actor_permissions,
        required_permission="human_task.submit",
        data_classification=DataClassification.INTERNAL,
        external_transfer=False,
        external_transfer_allowed=True,
        risk_tags=frozenset(),
        prohibited_risk_tags=frozenset(),
        estimated_cost=0,
        remaining_budget=0,
        provider_healthy=True,
        provider_health_version="human-task-center:active",
        tenant_policy_allowed=True,
        tenant_policy_version=candidate.governance_policy_ref.content_sha256,
        emergency_suspended=False,
        input_fields=tuple(action.input),
        decided_at=action.created_at,
    )


def _validate(
    snapshot: ExecutionPlanSnapshot,
    plan: ActionExecutionPlan,
    output: dict[str, object],
) -> OutputValidation:
    result = validate_action(snapshot, plan, output)
    return OutputValidation(
        result.accepted,
        result.standard_output,
        tuple(issue.__dict__ for issue in result.errors),
    )


def _select_context(
    contexts: dict[int, GovernanceContext], candidate: LockedProviderCandidate
) -> GovernanceContext:
    return contexts[candidate.ordinal]


def _evaluate_governance(
    candidate: LockedProviderCandidate, context: GovernanceContext
) -> GovernanceDecision:
    return GovernanceEvaluator().evaluate(candidate, context)
