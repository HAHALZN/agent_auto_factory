from __future__ import annotations

from uuid import NAMESPACE_URL, UUID, uuid5

from agent_contracts import (
    CapabilityGap,
    CapabilityRequirement,
    GapStatus,
    resource_content_sha256,
)
from agent_sdk.db.v5_models import CapabilityGapRecord, CapabilityRequirementRecord
from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession


class CapabilityGapRepository:
    """Tenant-scoped, deduplicated Capability Gap persistence over P1 tables."""

    def __init__(self, session: AsyncSession, *, workspace_id: UUID) -> None:
        self.session = session
        self.workspace_id = workspace_id

    async def upsert(
        self,
        requirement: CapabilityRequirement,
        gap: CapabilityGap,
        *,
        actor_id: UUID,
    ) -> CapabilityGap:
        if gap.requirement_ref.id != requirement.id:
            raise ValueError("Gap requirement identity mismatch")
        if gap.requirement_ref.content_sha256 != requirement.content_sha256:
            raise ValueError("Gap requirement hash mismatch")
        requirement_row = await self._persist_requirement(requirement, actor_id=actor_id)
        existing = await self.session.scalar(
            select(CapabilityGapRecord)
            .where(
                CapabilityGapRecord.workspace_id == self.workspace_id,
                CapabilityGapRecord.dedupe_key == gap.dedupe_key,
            )
            .with_for_update()
        )
        if existing is not None:
            persisted = self._contract(existing, requirement)
            if persisted.content_sha256 != gap.content_sha256:
                raise ValueError("IDEMPOTENCY_CONFLICT")
            return persisted
        row = CapabilityGapRecord(
            id=gap.id,
            workspace_id=self.workspace_id,
            dedupe_key=gap.dedupe_key,
            requirement_id=requirement_row.id,
            workflow_revision_id=UUID(requirement.workflow_revision_ref.id),
            stage_id=gap.stage_id,
            action_id=gap.action_id,
            resolution_outcome=gap.resolution_outcome,
            human_covered=gap.human_covered,
            status=gap.status,
            version=gap.version,
            priority=gap.priority,
            owner_id=gap.owner_id,
            missing_reason=gap.missing_reason,
            expected_contract=gap.expected_contract,
            constraints=gap.constraints,
            resolution=gap.resolution,
            created_by=actor_id,
        )
        self.session.add(row)
        await self.session.flush()
        return self._contract(row, requirement)

    async def list(
        self,
        *,
        status: GapStatus | None = None,
        priority: str | None = None,
        limit: int = 100,
    ) -> list[CapabilityGap]:
        statement: Select[tuple[CapabilityGapRecord]] = select(CapabilityGapRecord).where(
            CapabilityGapRecord.workspace_id == self.workspace_id
        )
        if status is not None:
            statement = statement.where(CapabilityGapRecord.status == status.value)
        if priority is not None:
            statement = statement.where(CapabilityGapRecord.priority == priority)
        rows = (
            await self.session.scalars(
                statement.order_by(
                    CapabilityGapRecord.priority.desc(),
                    CapabilityGapRecord.created_at,
                    CapabilityGapRecord.id,
                ).limit(limit)
            )
        ).all()
        requirements = await self._requirements({row.requirement_id for row in rows})
        return [self._contract(row, requirements[row.requirement_id]) for row in rows]

    async def get(self, gap_id: UUID) -> CapabilityGap:
        row = await self.session.scalar(
            select(CapabilityGapRecord).where(
                CapabilityGapRecord.workspace_id == self.workspace_id,
                CapabilityGapRecord.id == gap_id,
            )
        )
        if row is None:
            raise KeyError("Capability Gap not found")
        requirement_row = await self.session.get(CapabilityRequirementRecord, row.requirement_id)
        if requirement_row is None or requirement_row.workspace_id != self.workspace_id:
            raise KeyError("Capability Requirement not found")
        return self._contract(
            row, CapabilityRequirement.model_validate(requirement_row.requirement)
        )

    async def _persist_requirement(
        self, requirement: CapabilityRequirement, *, actor_id: UUID
    ) -> CapabilityRequirementRecord:
        row_id = uuid5(
            NAMESPACE_URL,
            f"v5:requirement:{self.workspace_id}:{requirement.id}:{requirement.version}",
        )
        row = await self.session.get(CapabilityRequirementRecord, row_id)
        if row is not None:
            if row.content_sha256 != requirement.content_sha256:
                raise ValueError("IDEMPOTENCY_CONFLICT")
            return row
        row = CapabilityRequirementRecord(
            id=row_id,
            workspace_id=self.workspace_id,
            workflow_revision_id=UUID(requirement.workflow_revision_ref.id),
            stage_id=requirement.stage_id,
            action_id=requirement.action_id,
            version=requirement.version,
            requirement=requirement.model_dump(mode="json"),
            content_sha256=requirement.content_sha256,
            created_by=actor_id,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def _requirements(
        self, ids: set[UUID]
    ) -> dict[UUID, CapabilityRequirement]:
        if not ids:
            return {}
        rows = (
            await self.session.scalars(
                select(CapabilityRequirementRecord).where(
                    CapabilityRequirementRecord.workspace_id == self.workspace_id,
                    CapabilityRequirementRecord.id.in_(ids),
                )
            )
        ).all()
        return {
            row.id: CapabilityRequirement.model_validate(row.requirement) for row in rows
        }

    @staticmethod
    def _contract(
        row: CapabilityGapRecord, requirement: CapabilityRequirement
    ) -> CapabilityGap:
        gap = CapabilityGap(
            id=row.id,
            dedupe_key=row.dedupe_key,
            requirement_ref={
                "id": requirement.id,
                "version": requirement.version,
                "content_sha256": requirement.content_sha256,
            },
            workflow_revision_ref=requirement.workflow_revision_ref,
            stage_id=row.stage_id,
            action_id=row.action_id,
            resolution_outcome=row.resolution_outcome,
            human_covered=row.human_covered,
            missing_reason=row.missing_reason,
            expected_contract=row.expected_contract,
            constraints=row.constraints,
            priority=row.priority,
            owner_id=row.owner_id,
            version=row.version,
            status=row.status,
            resolution=row.resolution,
            content_sha256="0" * 64,
        )
        return gap.model_copy(update={"content_sha256": resource_content_sha256(gap)})
