from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from agent_contracts import (
    GraphCandidateView,
    GraphPatch,
    GraphPatchOperation,
    GraphPatchStatus,
    WorkflowDraftRevision,
)
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from workflow_core import (
    GraphPatchConflict,
    GraphPatchInvalid,
    applied_revision,
    build_graph_patch,
    candidate_view,
    initial_revision,
    merge_pending_patch,
    reverse_patch_operations,
)

from algorithm_api.models import GraphPatchRecord, WorkflowDraftRevisionRecord

_PENDING = {
    GraphPatchStatus.PROPOSED.value,
    GraphPatchStatus.VALIDATING.value,
    GraphPatchStatus.VALIDATED.value,
}


class GraphRevisionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def ensure_revision_zero(
        self, *, session_id: UUID, actor_id: str
    ) -> WorkflowDraftRevision:
        existing = await self.latest_revision(session_id=session_id, for_update=True)
        if existing is not None:
            return existing
        revision = initial_revision(session_id=str(session_id), actor_id=actor_id)
        self.session.add(self._revision_record(revision))
        await self.session.flush()
        return revision

    async def latest_revision(
        self, *, session_id: UUID, for_update: bool = False
    ) -> WorkflowDraftRevision | None:
        statement = (
            select(WorkflowDraftRevisionRecord)
            .where(WorkflowDraftRevisionRecord.session_id == session_id)
            .order_by(desc(WorkflowDraftRevisionRecord.revision))
            .limit(1)
        )
        if for_update:
            statement = statement.with_for_update()
        record = await self.session.scalar(statement)
        return self._revision(record) if record else None

    async def pending_patch(
        self, *, session_id: UUID, for_update: bool = False
    ) -> GraphPatch | None:
        statement = (
            select(GraphPatchRecord)
            .where(
                GraphPatchRecord.session_id == session_id,
                GraphPatchRecord.status.in_(_PENDING),
            )
            .order_by(desc(GraphPatchRecord.created_at))
            .limit(1)
        )
        if for_update:
            statement = statement.with_for_update()
        record = await self.session.scalar(statement)
        return self._patch(record) if record else None

    async def propose(
        self,
        *,
        session_id: UUID,
        actor_id: str,
        message_id: str,
        operations: list[GraphPatchOperation],
    ) -> GraphCandidateView:
        committed = await self.ensure_revision_zero(session_id=session_id, actor_id=actor_id)
        pending = await self.pending_patch(session_id=session_id, for_update=True)
        if pending is None:
            patch = build_graph_patch(
                session_id=str(session_id),
                base_revision=committed.revision,
                operations=operations,
                message_id=message_id,
            )
        elif (
            pending.base_revision == 0
            and pending.operations[0].op == "INITIALIZE_GRAPH"
            and operations[0].op == "INITIALIZE_GRAPH"
        ):
            superseded = pending.model_copy(
                update={
                    "status": GraphPatchStatus.SUPERSEDED,
                    "updated_at": datetime.now(UTC),
                }
            )
            existing = await self.session.get(GraphPatchRecord, UUID(superseded.id))
            if existing is not None:
                existing.status = superseded.status.value
                existing.updated_at = superseded.updated_at
            patch = build_graph_patch(
                session_id=str(session_id),
                base_revision=0,
                operations=operations,
                message_id=message_id,
                supersedes_patch_id=pending.id,
            )
        else:
            superseded, patch = merge_pending_patch(
                pending, operations=operations, message_id=message_id
            )
            existing = await self.session.get(GraphPatchRecord, UUID(superseded.id))
            if existing is not None:
                existing.status = superseded.status.value
                existing.updated_at = superseded.updated_at
        try:
            view = candidate_view(committed, patch)
            patch = patch.model_copy(update={"status": GraphPatchStatus.VALIDATED})
            view = view.model_copy(update={"pending_patch": patch})
        except (GraphPatchInvalid, ValueError) as exc:
            patch = patch.model_copy(
                update={
                    "status": GraphPatchStatus.INVALID,
                    "validation_errors": [str(exc)],
                }
            )
            self.session.add(self._patch_record(patch))
            await self.session.flush()
            raise GraphPatchInvalid(str(exc)) from exc
        self.session.add(self._patch_record(patch))
        await self.session.flush()
        return view

    async def candidate(self, *, session_id: UUID) -> GraphCandidateView:
        committed = await self.latest_revision(session_id=session_id)
        patch = await self.pending_patch(session_id=session_id)
        if committed is None or patch is None:
            raise KeyError("graph candidate not found")
        return candidate_view(committed, patch)

    async def confirm(
        self,
        *,
        session_id: UUID,
        patch_id: UUID,
        base_revision: int,
        patch_sha256: str,
        actor_id: str,
    ) -> WorkflowDraftRevision:
        committed = await self.latest_revision(session_id=session_id, for_update=True)
        record = await self.session.scalar(
            select(GraphPatchRecord)
            .where(
                GraphPatchRecord.id == patch_id,
                GraphPatchRecord.session_id == session_id,
            )
            .with_for_update()
        )
        if committed is None or record is None:
            raise KeyError("graph patch not found")
        patch = self._patch(record)
        if base_revision != committed.revision or base_revision != patch.base_revision:
            raise GraphPatchConflict("patch base revision is stale")
        revision, applied = applied_revision(
            committed,
            patch,
            actor_id=actor_id,
            expected_hash=patch_sha256,
        )
        record.status = applied.status.value
        record.updated_at = applied.updated_at
        self.session.add(self._revision_record(revision))
        await self.session.flush()
        return revision

    async def reject(self, *, session_id: UUID, patch_id: UUID) -> GraphPatch:
        record = await self.session.scalar(
            select(GraphPatchRecord)
            .where(
                GraphPatchRecord.id == patch_id,
                GraphPatchRecord.session_id == session_id,
            )
            .with_for_update()
        )
        if record is None:
            raise KeyError("graph patch not found")
        if record.status not in _PENDING:
            raise GraphPatchConflict("graph patch is not pending")
        record.status = GraphPatchStatus.REJECTED.value
        record.updated_at = datetime.now(UTC)
        await self.session.flush()
        return self._patch(record)

    async def revert(
        self,
        *,
        session_id: UUID,
        target_revision: int,
        actor_id: str,
        message_id: str,
    ) -> WorkflowDraftRevision:
        committed = await self.latest_revision(session_id=session_id, for_update=True)
        target_record = await self.session.scalar(
            select(WorkflowDraftRevisionRecord).where(
                WorkflowDraftRevisionRecord.session_id == session_id,
                WorkflowDraftRevisionRecord.revision == target_revision,
            )
        )
        if committed is None or committed.graph is None or target_record is None:
            raise KeyError("workflow revision not found")
        target = self._revision(target_record)
        if target.graph is None:
            raise GraphPatchInvalid("Revision 0 cannot be restored as an executable graph")
        if await self.pending_patch(session_id=session_id, for_update=True) is not None:
            raise GraphPatchConflict("reject the pending Patch before reverting a revision")
        operations = reverse_patch_operations(committed.graph, target.graph)
        patch = build_graph_patch(
            session_id=str(session_id),
            base_revision=committed.revision,
            operations=operations,
            message_id=message_id,
        ).model_copy(update={"status": GraphPatchStatus.VALIDATED})
        self.session.add(self._patch_record(patch))
        await self.session.flush()
        return await self.confirm(
            session_id=session_id,
            patch_id=UUID(patch.id),
            base_revision=committed.revision,
            patch_sha256=patch.patch_sha256,
            actor_id=actor_id,
        )

    @staticmethod
    def _revision(record: WorkflowDraftRevisionRecord) -> WorkflowDraftRevision:
        return WorkflowDraftRevision(
            id=str(record.id),
            session_id=str(record.session_id),
            revision=record.revision,
            graph=record.graph,
            graph_sha256=record.graph_sha256,
            created_from_patch_id=(
                str(record.created_from_patch_id) if record.created_from_patch_id else None
            ),
            created_by=record.created_by,
            created_at=record.created_at,
        )

    @staticmethod
    def _patch(record: GraphPatchRecord) -> GraphPatch:
        return GraphPatch(
            id=str(record.id),
            session_id=str(record.session_id),
            base_revision=record.base_revision,
            operations=record.operations,
            patch_sha256=record.patch_sha256,
            status=GraphPatchStatus(record.status),
            validation_errors=list(record.validation_errors),
            supersedes_patch_id=(
                str(record.supersedes_patch_id) if record.supersedes_patch_id else None
            ),
            created_by_message_id=record.created_by_message_id,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )

    @staticmethod
    def _revision_record(revision: WorkflowDraftRevision) -> WorkflowDraftRevisionRecord:
        return WorkflowDraftRevisionRecord(
            id=UUID(revision.id),
            session_id=UUID(revision.session_id),
            revision=revision.revision,
            graph=revision.graph.model_dump(mode="json") if revision.graph else None,
            graph_sha256=revision.graph_sha256,
            created_from_patch_id=(
                UUID(revision.created_from_patch_id)
                if revision.created_from_patch_id
                else None
            ),
            created_by=revision.created_by,
            created_at=revision.created_at,
        )

    @staticmethod
    def _patch_record(patch: GraphPatch) -> GraphPatchRecord:
        return GraphPatchRecord(
            id=UUID(patch.id),
            session_id=UUID(patch.session_id),
            base_revision=patch.base_revision,
            status=patch.status.value,
            patch_sha256=patch.patch_sha256,
            operations=[item.model_dump(mode="json") for item in patch.operations],
            validation_errors=patch.validation_errors,
            supersedes_patch_id=(
                UUID(patch.supersedes_patch_id) if patch.supersedes_patch_id else None
            ),
            created_by_message_id=patch.created_by_message_id,
            created_at=patch.created_at,
            updated_at=patch.updated_at,
        )
