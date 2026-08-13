"""Governed orchestration for structural promotion and drift changes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from agent_contracts import PromotionEvaluation, ResourceRefV5
from algorithm_core import (
    DriftPolicy,
    DriftWindow,
    PromotionEvidence,
    PromotionPolicy,
    evaluate_drift,
    evaluate_promotion,
)


class AutomationChangePublisher(Protocol):
    async def create_binding(
        self, evaluation: PromotionEvaluation
    ) -> ResourceRefV5: ...

    async def compile_release(
        self,
        *,
        current_release_ref: ResourceRefV5,
        new_binding_ref: ResourceRefV5,
        evaluation: PromotionEvaluation,
    ) -> ResourceRefV5: ...


@dataclass(frozen=True, slots=True)
class LifecycleChange:
    evaluation: PromotionEvaluation
    previous_release_ref: ResourceRefV5
    active_run_snapshot_ref: ResourceRefV5


class AutomationLifecycleService:
    """Creates new immutable resources while leaving active Runs untouched."""

    def __init__(self, publisher: AutomationChangePublisher) -> None:
        self.publisher = publisher

    async def approve_promotion(
        self,
        evidence: PromotionEvidence,
        policy: PromotionPolicy,
        *,
        current_release_ref: ResourceRefV5,
        active_run_snapshot_ref: ResourceRefV5,
    ) -> LifecycleChange:
        pending = evaluate_promotion(evidence, policy)
        if pending.decision != "PENDING":
            raise ValueError("promotion evidence is not eligible")
        binding_ref, release_ref = await self._publish(pending, current_release_ref)
        approved = evaluate_promotion(
            evidence,
            policy,
            approve=True,
            new_binding_ref=binding_ref,
            new_release_ref=release_ref,
        )
        return LifecycleChange(approved, current_release_ref, active_run_snapshot_ref)

    async def approve_demotion(
        self,
        baseline: DriftWindow,
        current: DriftWindow,
        policy: DriftPolicy,
        *,
        current_release_ref: ResourceRefV5,
        active_run_snapshot_ref: ResourceRefV5,
    ) -> LifecycleChange:
        pending = evaluate_drift(baseline, current, policy)
        if pending.decision != "PENDING":
            raise ValueError("drift evidence is not actionable")
        binding_ref, release_ref = await self._publish(pending, current_release_ref)
        approved = evaluate_drift(
            baseline,
            current,
            policy,
            approve=True,
            new_binding_ref=binding_ref,
            new_release_ref=release_ref,
        )
        return LifecycleChange(approved, current_release_ref, active_run_snapshot_ref)

    async def _publish(
        self,
        evaluation: PromotionEvaluation,
        current_release_ref: ResourceRefV5,
    ) -> tuple[ResourceRefV5, ResourceRefV5]:
        binding_ref = await self.publisher.create_binding(evaluation)
        if binding_ref == evaluation.current_binding_ref:
            raise ValueError("lifecycle change must create a new Binding")
        release_ref = await self.publisher.compile_release(
            current_release_ref=current_release_ref,
            new_binding_ref=binding_ref,
            evaluation=evaluation,
        )
        if release_ref == current_release_ref:
            raise ValueError("lifecycle change must create a new Release")
        return binding_ref, release_ref
