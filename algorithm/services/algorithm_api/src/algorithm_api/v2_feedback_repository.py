from __future__ import annotations

from agent_contracts import PlanningFeedback
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from algorithm_api.models import PlanningFeedbackRecord, PlanningQualityRecord


class PlanningFeedbackRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record(self, feedback: PlanningFeedback) -> None:
        statement = insert(PlanningFeedbackRecord).values(
            id=feedback.id,
            workspace_id=feedback.workspace_id,
            session_id=feedback.session_id,
            draft_id=feedback.draft_id,
            outcome=feedback.outcome,
            feedback=feedback.model_dump(mode="json"),
        )
        result = await self.session.execute(
            statement.on_conflict_do_nothing(index_elements=["id"]).returning(
                PlanningFeedbackRecord.id
            )
        )
        if result.scalar_one_or_none() is None:
            return
        increments = _increments(feedback)
        for subject_id in sorted(set(feedback.subject_ids)):
            quality = insert(PlanningQualityRecord).values(
                workspace_id=feedback.workspace_id,
                scenario_id=feedback.scenario_id,
                subject_id=subject_id,
                **increments,
            )
            await self.session.execute(
                quality.on_conflict_do_update(
                    index_elements=["workspace_id", "scenario_id", "subject_id"],
                    set_={
                        key: getattr(PlanningQualityRecord, key) + value
                        for key, value in increments.items()
                    },
                )
            )

    async def scores(
        self,
        *,
        workspace_id: str,
        subject_ids: list[str],
        scenario_id: str = "global",
    ) -> dict[str, float]:
        if not subject_ids:
            return {}
        rows = await self.session.scalars(
            select(PlanningQualityRecord).where(
                PlanningQualityRecord.workspace_id == workspace_id,
                PlanningQualityRecord.scenario_id == scenario_id,
                PlanningQualityRecord.subject_id.in_(subject_ids),
            )
        )
        return {row.subject_id: _quality_score(row) for row in rows}


def _increments(feedback: PlanningFeedback) -> dict[str, int | float]:
    return {
        "accepted_count": int(feedback.outcome == "plan_accepted"),
        "rejected_count": int(feedback.outcome == "plan_rejected"),
        "success_count": int(feedback.outcome in {"sandbox_succeeded", "run_succeeded"}),
        "failure_count": int(feedback.outcome in {"sandbox_failed", "run_failed"}),
        "human_intervention_count": int(feedback.outcome == "human_intervention"),
        "total_cost": feedback.cost,
        "total_latency_seconds": feedback.latency_seconds,
    }


def _quality_score(row: PlanningQualityRecord) -> float:
    # Beta priors keep unseen/new capabilities at the neutral score 0.5.
    acceptance = (row.accepted_count + 1) / (
        row.accepted_count + row.rejected_count + 2
    )
    completion = (row.success_count + 1) / (row.success_count + row.failure_count + 2)
    intervention_penalty = min(
        row.human_intervention_count / max(row.success_count + row.failure_count, 1),
        1,
    )
    return max(0.0, min(1.0, 0.4 * acceptance + 0.6 * completion - 0.1 * intervention_penalty))
