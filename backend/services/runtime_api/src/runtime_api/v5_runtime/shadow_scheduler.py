"""Restart-safe reconciliation for out-of-band Shadow evaluations.

No business queue or Shadow table is introduced.  The reconciler derives work
from completed authoritative Actions and an approved Shadow policy, while the
locked Worker request and evaluation sink provide idempotent replay boundaries.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from agent_contracts import (
    ActionExecution,
    ActionExecutionPlan,
    LockedProviderCandidate,
    ResourceRefV5,
    content_sha256,
)

from runtime_api.v5_runtime.automatic_execution import (
    AutomaticExecutionAudit,
    LockedExecutionResources,
    OutputValidation,
)
from runtime_api.v5_runtime.governance import GovernanceContext
from runtime_api.v5_runtime.shadow import ShadowEvaluationReport, ShadowExecutor


@dataclass(frozen=True, slots=True)
class ShadowCandidateJob:
    action: ActionExecution
    plan: ActionExecutionPlan
    release_ref: ResourceRefV5
    resources: Mapping[int, LockedExecutionResources]
    governance_context: Callable[[LockedProviderCandidate], GovernanceContext]
    validate_output: Callable[[dict[str, object]], OutputValidation]
    audit: AutomaticExecutionAudit | None = None

    @property
    def idempotency_key(self) -> str:
        return "shadow-report:" + content_sha256(
            {
                "action_execution_id": str(self.action.id),
                "action_output_sha256": content_sha256(
                    self.action.standard_output or {}
                ),
                "binding_ref": self.plan.execution_binding_ref.model_dump(mode="json"),
                "release_ref": self.release_ref.model_dump(mode="json"),
            }
        )


class ShadowEvaluationSink:
    """Tiny persistence boundary normally backed by PromotionEvaluation."""

    async def contains(self, idempotency_key: str) -> bool:  # pragma: no cover - protocol hook
        raise NotImplementedError

    async def persist(
        self, idempotency_key: str, report: ShadowEvaluationReport
    ) -> None:  # pragma: no cover - protocol hook
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class ShadowReconcileResult:
    evaluated: tuple[str, ...]
    replayed: tuple[str, ...]


class ShadowReconciler:
    def __init__(self, executor: ShadowExecutor, sink: ShadowEvaluationSink) -> None:
        self.executor = executor
        self.sink = sink

    async def reconcile(
        self, jobs: Sequence[ShadowCandidateJob]
    ) -> ShadowReconcileResult:
        evaluated: list[str] = []
        replayed: list[str] = []
        for job in sorted(jobs, key=lambda item: str(item.action.id)):
            if job.action.status != "COMPLETED" or job.action.standard_output is None:
                continue
            key = job.idempotency_key
            if await self.sink.contains(key):
                replayed.append(key)
                continue
            report = await self.executor.evaluate(
                job.action,
                job.plan,
                authoritative_output=job.action.standard_output,
                release_ref=job.release_ref,
                resources=dict(job.resources),
                governance_context=job.governance_context,
                validate_output=job.validate_output,
                audit=job.audit,
            )
            if report.affected_business_result:
                raise RuntimeError("Shadow report attempted to affect business state")
            await self.sink.persist(key, report)
            evaluated.append(key)
        return ShadowReconcileResult(tuple(evaluated), tuple(replayed))


class MemoryShadowEvaluationSink(ShadowEvaluationSink):
    def __init__(self) -> None:
        self.reports: dict[str, ShadowEvaluationReport] = {}

    async def contains(self, idempotency_key: str) -> bool:
        return idempotency_key in self.reports

    async def persist(
        self, idempotency_key: str, report: ShadowEvaluationReport
    ) -> None:
        existing = self.reports.get(idempotency_key)
        if existing is not None and existing != report:
            raise ValueError("Shadow evaluation replay changed immutable content")
        self.reports[idempotency_key] = report
