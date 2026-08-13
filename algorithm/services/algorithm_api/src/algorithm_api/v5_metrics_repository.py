"""Tenant-scoped persistence for immutable V5 process metric windows."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from agent_contracts import ProcessMetricObservation, resource_content_sha256
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from algorithm_api.v5_models import ProcessMetricObservationRecord


class V5MetricsRepository:
    def __init__(self, session: AsyncSession, *, workspace_id: UUID) -> None:
        self.session = session
        self.workspace_id = workspace_id

    async def append(
        self, observations: Iterable[ProcessMetricObservation]
    ) -> list[ProcessMetricObservation]:
        persisted: list[ProcessMetricObservation] = []
        for item in observations:
            if item.content_sha256 != resource_content_sha256(item):
                raise ValueError("CONTENT_HASH_MISMATCH")
            existing = await self.session.get(ProcessMetricObservationRecord, item.id)
            if existing is not None:
                current = _observation(existing)
                if current != item:
                    raise ValueError("metric window replay changed immutable content")
                persisted.append(current)
                continue
            self.session.add(
                ProcessMetricObservationRecord(
                    id=item.id,
                    workspace_id=self.workspace_id,
                    workflow_revision_ref=item.workflow_revision_ref.model_dump(mode="json"),
                    workflow_revision_ref_hash=item.workflow_revision_ref.content_sha256,
                    stage_id=item.stage_id,
                    action_contract_ref=(
                        item.action_contract_ref.model_dump(mode="json")
                        if item.action_contract_ref
                        else None
                    ),
                    action_contract_ref_hash=(
                        item.action_contract_ref.content_sha256
                        if item.action_contract_ref
                        else ""
                    ),
                    binding_ref=(
                        item.binding_ref.model_dump(mode="json")
                        if item.binding_ref
                        else None
                    ),
                    binding_ref_hash=(
                        item.binding_ref.content_sha256 if item.binding_ref else ""
                    ),
                    provider_ref=(
                        item.provider_ref.model_dump(mode="json")
                        if item.provider_ref
                        else None
                    ),
                    provider_ref_hash=(
                        item.provider_ref.content_sha256 if item.provider_ref else ""
                    ),
                    dataset_ref=(
                        item.dataset_ref.model_dump(mode="json")
                        if item.dataset_ref
                        else None
                    ),
                    dataset_ref_hash=(
                        item.dataset_ref.content_sha256 if item.dataset_ref else ""
                    ),
                    snapshot_ref=item.snapshot_ref.model_dump(mode="json"),
                    snapshot_ref_hash=item.snapshot_ref.content_sha256,
                    window_version=item.window_version,
                    metric_name=item.metric_name,
                    metric_value=item.metric_value,
                    sample_count=item.sample_count,
                    dimensions=item.dimensions,
                    window_start=item.window_start,
                    window_end=item.window_end,
                    content_sha256=item.content_sha256,
                )
            )
            persisted.append(item)
        await self.session.flush()
        return persisted

    async def list_window(
        self,
        *,
        workflow_revision_hash: str,
        stage_id: str,
        window_start: datetime,
        window_end: datetime,
        action_contract_hash: str | None = None,
        binding_hash: str | None = None,
        provider_hash: str | None = None,
        dataset_hash: str | None = None,
        snapshot_hash: str | None = None,
    ) -> list[ProcessMetricObservation]:
        statement = select(ProcessMetricObservationRecord).where(
            ProcessMetricObservationRecord.workspace_id == self.workspace_id,
            ProcessMetricObservationRecord.workflow_revision_ref_hash
            == workflow_revision_hash,
            ProcessMetricObservationRecord.stage_id == stage_id,
            ProcessMetricObservationRecord.window_start >= window_start,
            ProcessMetricObservationRecord.window_end <= window_end,
        )
        exact_filters = (
            (ProcessMetricObservationRecord.action_contract_ref_hash, action_contract_hash),
            (ProcessMetricObservationRecord.binding_ref_hash, binding_hash),
            (ProcessMetricObservationRecord.provider_ref_hash, provider_hash),
            (ProcessMetricObservationRecord.dataset_ref_hash, dataset_hash),
            (ProcessMetricObservationRecord.snapshot_ref_hash, snapshot_hash),
        )
        for column, value in exact_filters:
            if value is not None:
                statement = statement.where(column == value)
        rows = (
            await self.session.scalars(
                statement.order_by(
                    ProcessMetricObservationRecord.window_start,
                    ProcessMetricObservationRecord.window_version,
                    ProcessMetricObservationRecord.metric_name,
                )
            )
        ).all()
        return [_observation(row) for row in rows]


def _observation(row: ProcessMetricObservationRecord) -> ProcessMetricObservation:
    return ProcessMetricObservation(
        id=row.id,
        workflow_revision_ref=row.workflow_revision_ref,
        stage_id=row.stage_id,
        action_contract_ref=row.action_contract_ref,
        binding_ref=row.binding_ref,
        provider_ref=row.provider_ref,
        dataset_ref=row.dataset_ref,
        snapshot_ref=row.snapshot_ref,
        window_version=row.window_version,
        metric_name=row.metric_name,
        metric_value=row.metric_value,
        sample_count=row.sample_count,
        dimensions=row.dimensions,
        window_start=row.window_start,
        window_end=row.window_end,
        content_sha256=row.content_sha256,
    )
