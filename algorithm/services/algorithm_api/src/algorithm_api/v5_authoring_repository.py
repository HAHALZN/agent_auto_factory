"""Append-only persistence for V5 Workflow authoring candidates."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal, cast
from uuid import NAMESPACE_URL, UUID, uuid5

from agent_contracts import (
    ConfirmWorkflowCandidateRequest,
    PatchStatus,
    PatchValidationReport,
    RejectPatchV5Request,
    ResourceRefV5,
    StageFlowCandidateView,
    StageFlowPatch,
    WorkflowCandidateView,
    WorkflowGraphV5,
    WorkflowPatch,
    WorkflowRevision,
    resource_content_sha256,
)
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from workflow_core import CandidateConflict, V5CandidateService

from algorithm_api.v5_models import (
    StageFlowPatchV5Record,
    WorkflowPatchV5Record,
    WorkflowRevisionRecordV5,
)

PatchKind = Literal["workflow", "stage_flow"]
_PENDING = {
    PatchStatus.PROPOSED.value,
    PatchStatus.VALIDATING.value,
    PatchStatus.VALIDATED.value,
}


class V5AuthoringRepository:
    def __init__(self, session: AsyncSession, *, workspace_id: UUID) -> None:
        self.session = session
        self.workspace_id = workspace_id
        self.service = V5CandidateService()

    async def create_initial_revision(
        self, revision: WorkflowRevision
    ) -> WorkflowRevision:
        if revision.workspace_id != self.workspace_id or revision.revision != 1:
            raise CandidateConflict("initial revision identity mismatch")
        existing = await self.latest_revision(revision.workflow_id, for_update=True)
        if existing is not None:
            if existing.content_hash != revision.content_hash:
                raise CandidateConflict("Workflow already has a different initial revision")
            return existing
        self.session.add(self._revision_record(revision))
        await self.session.flush()
        return revision

    async def latest_revision(
        self, workflow_id: str, *, for_update: bool = False
    ) -> WorkflowRevision | None:
        statement = (
            select(WorkflowRevisionRecordV5)
            .where(
                WorkflowRevisionRecordV5.workspace_id == self.workspace_id,
                WorkflowRevisionRecordV5.workflow_id == workflow_id,
            )
            .order_by(desc(WorkflowRevisionRecordV5.revision))
            .limit(1)
        )
        if for_update:
            statement = statement.with_for_update()
        row = await self.session.scalar(statement)
        return self._revision(row) if row is not None else None

    async def revision(self, workflow_id: str, revision: int) -> WorkflowRevision:
        row: Any = await self.session.scalar(
            select(WorkflowRevisionRecordV5).where(
                WorkflowRevisionRecordV5.workspace_id == self.workspace_id,
                WorkflowRevisionRecordV5.workflow_id == workflow_id,
                WorkflowRevisionRecordV5.revision == revision,
            )
        )
        if row is None:
            raise KeyError("workflow revision not found")
        return self._revision(row)

    async def revision_by_id(self, revision_id: UUID) -> WorkflowRevision:
        row = await self.session.scalar(
            select(WorkflowRevisionRecordV5).where(
                WorkflowRevisionRecordV5.workspace_id == self.workspace_id,
                WorkflowRevisionRecordV5.id == revision_id,
            )
        )
        if row is None:
            raise KeyError("workflow revision not found")
        return self._revision(row)

    async def propose(
        self, patch: WorkflowPatch | StageFlowPatch, *, actor_id: str
    ) -> WorkflowCandidateView | StageFlowCandidateView:
        if patch.created_by != actor_id:
            patch = patch.model_copy(update={"created_by": actor_id})
            patch = patch.model_copy(
                update={"content_sha256": resource_content_sha256(patch)}
            )
        base = await self.latest_revision(patch.workflow_id, for_update=True)
        if base is None:
            raise KeyError("workflow revision not found")
        if isinstance(patch, StageFlowPatch):
            return await self._propose_stage_flow(base, patch)
        return await self._propose_workflow(base, patch)

    async def candidate(
        self, workflow_id: str, *, kind: PatchKind = "workflow", stage_id: str | None = None
    ) -> WorkflowCandidateView | StageFlowCandidateView:
        model = WorkflowPatchV5Record if kind == "workflow" else StageFlowPatchV5Record
        predicates = [
            model.workspace_id == self.workspace_id,
            model.workflow_id == workflow_id,
            model.status.in_(_PENDING),
        ]
        if kind == "stage_flow":
            if stage_id is None:
                raise ValueError("stage_id is required for a StageFlow candidate")
            predicates.append(StageFlowPatchV5Record.stage_id == stage_id)
        row: Any = await self.session.scalar(
            select(model).where(*predicates).order_by(desc(model.created_at)).limit(1)
        )
        if row is None:
            raise KeyError("workflow candidate not found")
        base = await self.revision(workflow_id, row.base_revision)
        return self._view_from_row(base, row, kind=kind)

    async def reject(
        self,
        patch_id: UUID,
        request: RejectPatchV5Request,
        *,
        actor_id: str,
        kind: PatchKind = "workflow",
    ) -> WorkflowPatch | StageFlowPatch:
        row = await self._patch_row(patch_id, kind=kind, for_update=True)
        if row.status not in _PENDING:
            raise CandidateConflict("INVALID_STATE_TRANSITION: patch is not pending")
        row.status = PatchStatus.REJECTED.value
        row.rejected_by = actor_id
        row.rejected_at = datetime.now(UTC)
        row.rejection_reason = request.reason
        await self.session.flush()
        return self._patch(row, kind=kind).model_copy(update={"status": PatchStatus.REJECTED})

    async def revise(
        self,
        previous_patch_id: UUID,
        patch: WorkflowPatch | StageFlowPatch,
        *,
        actor_id: str,
    ) -> WorkflowCandidateView | StageFlowCandidateView:
        kind: PatchKind = "stage_flow" if isinstance(patch, StageFlowPatch) else "workflow"
        previous = await self._patch_row(previous_patch_id, kind=kind, for_update=True)
        if previous.status not in _PENDING:
            raise CandidateConflict("INVALID_STATE_TRANSITION: patch is not pending")
        previous.status = PatchStatus.SUPERSEDED.value
        previous.updated_at = datetime.now(UTC)
        view = await self.propose(patch, actor_id=actor_id)
        new_row = await self._patch_row(UUID(patch.id), kind=kind, for_update=True)
        new_row.supersedes_patch_id = previous_patch_id
        await self.session.flush()
        return view

    async def confirm(
        self,
        patch_id: UUID,
        request: ConfirmWorkflowCandidateRequest,
        *,
        actor_id: str,
        kind: PatchKind = "workflow",
    ) -> WorkflowRevision:
        row = await self._patch_row(patch_id, kind=kind, for_update=True)
        if row.status == PatchStatus.CONFIRMED.value:
            confirmed = await self.latest_revision(row.workflow_id)
            if confirmed is None or confirmed.created_from_patch_id != patch_id:
                raise CandidateConflict("confirmed patch revision is missing")
            return confirmed
        if row.status not in _PENDING:
            raise CandidateConflict("INVALID_STATE_TRANSITION: patch is not pending")
        base = await self.latest_revision(row.workflow_id, for_update=True)
        if base is None or base.revision != row.base_revision:
            raise CandidateConflict("STALE_BASE_REVISION")
        public_view = self._view_from_row(base, row, kind=kind)
        candidate = self._workflow_candidate(base, row, public_view)
        revision = self.service.confirm(
            base,
            candidate,
            request,
            actor_id=actor_id,
            confirmed_at=datetime.now(UTC),
        )
        row.status = PatchStatus.CONFIRMED.value
        row.updated_at = datetime.now(UTC)
        self.session.add(self._revision_record(revision))
        await self.session.flush()
        return revision

    async def _propose_workflow(
        self, base: WorkflowRevision, patch: WorkflowPatch
    ) -> WorkflowCandidateView:
        existing = await self._existing_patch(WorkflowPatchV5Record, patch)
        if existing is not None:
            return self._view_from_row(base, existing, kind="workflow")  # type: ignore[return-value]
        self._ensure_no_pending(await self._pending_row(WorkflowPatchV5Record, patch))
        view = self.service.propose_workflow(base, patch)
        view = view.model_copy(
            update={
                "pending_patch": patch.model_copy(update={"status": PatchStatus.VALIDATED})
            }
        )
        self.session.add(
            WorkflowPatchV5Record(
                id=UUID(patch.id),
                workspace_id=self.workspace_id,
                workflow_id=patch.workflow_id,
                base_revision=patch.base_revision,
                base_content_hash=patch.base_content_sha256,
                status=PatchStatus.VALIDATED.value,
                patch=patch.model_dump(mode="json"),
                content_hash=patch.content_sha256,
                validation_report=view.validation_report.model_dump(mode="json"),
                candidate=view.candidate_graph.model_dump(mode="json"),
                candidate_content_hash=view.content_hash,
                source_message_ids=patch.source_message_ids,
                created_by=patch.created_by,
                created_at=patch.created_at,
                updated_at=patch.created_at,
            )
        )
        await self.session.flush()
        return view

    async def _propose_stage_flow(
        self, base: WorkflowRevision, patch: StageFlowPatch
    ) -> StageFlowCandidateView:
        existing = await self._existing_patch(StageFlowPatchV5Record, patch)
        if existing is not None:
            return self._view_from_row(base, existing, kind="stage_flow")  # type: ignore[return-value]
        self._ensure_no_pending(await self._pending_row(StageFlowPatchV5Record, patch))
        view = self.service.propose_stage_flow(base, patch)
        view = view.model_copy(
            update={
                "pending_patch": patch.model_copy(update={"status": PatchStatus.VALIDATED})
            }
        )
        report = self.service.validator.validate_stage_flow_patch(base.graph, patch)  # type: ignore[attr-defined]
        from workflow_core import apply_stage_flow_operations

        candidate_graph = apply_stage_flow_operations(base.graph, patch)
        self.session.add(
            StageFlowPatchV5Record(
                id=UUID(patch.id),
                workspace_id=self.workspace_id,
                workflow_id=patch.workflow_id,
                stage_id=patch.stage_id,
                base_revision=patch.base_revision,
                base_content_hash=patch.base_content_sha256,
                status=PatchStatus.VALIDATED.value,
                patch=patch.model_dump(mode="json"),
                content_hash=patch.content_sha256,
                validation_report=report.model_dump(mode="json"),
                candidate=candidate_graph.model_dump(mode="json"),
                candidate_content_hash=resource_content_sha256(candidate_graph),
                source_message_ids=patch.source_message_ids,
                created_by=patch.created_by,
                created_at=patch.created_at,
                updated_at=patch.created_at,
            )
        )
        await self.session.flush()
        return view

    async def _existing_patch(
        self,
        model: Any,
        patch: WorkflowPatch | StageFlowPatch,
    ) -> WorkflowPatchV5Record | StageFlowPatchV5Record | None:
        return await self.session.scalar(
            select(model).where(
                model.workspace_id == self.workspace_id,
                model.workflow_id == patch.workflow_id,
                model.content_hash == patch.content_sha256,
            )
        )

    async def _pending_row(
        self,
        model: Any,
        patch: WorkflowPatch | StageFlowPatch,
    ) -> WorkflowPatchV5Record | StageFlowPatchV5Record | None:
        predicates = [
            model.workspace_id == self.workspace_id,
            model.workflow_id == patch.workflow_id,
            model.status.in_(_PENDING),
        ]
        if isinstance(patch, StageFlowPatch):
            predicates.append(model.stage_id == patch.stage_id)
        return await self.session.scalar(select(model).where(*predicates).with_for_update())

    @staticmethod
    def _ensure_no_pending(row: object | None) -> None:
        if row is not None:
            raise CandidateConflict("INVALID_STATE_TRANSITION: a different patch is pending")

    async def _patch_row(
        self, patch_id: UUID, *, kind: PatchKind, for_update: bool
    ) -> WorkflowPatchV5Record | StageFlowPatchV5Record:
        model = WorkflowPatchV5Record if kind == "workflow" else StageFlowPatchV5Record
        statement = select(model).where(
            model.workspace_id == self.workspace_id, model.id == patch_id
        )
        if for_update:
            statement = statement.with_for_update()
        row: Any = await self.session.scalar(statement)
        if row is None:
            raise KeyError("workflow candidate not found")
        return cast(WorkflowPatchV5Record | StageFlowPatchV5Record, row)

    def _view_from_row(
        self,
        base: WorkflowRevision,
        row: WorkflowPatchV5Record | StageFlowPatchV5Record,
        *,
        kind: PatchKind,
    ) -> WorkflowCandidateView | StageFlowCandidateView:
        patch = self._patch(row, kind=kind)
        if isinstance(patch, StageFlowPatch):
            return self.service.propose_stage_flow(base, patch)
        candidate_graph = WorkflowGraphV5.model_validate(row.candidate)
        return WorkflowCandidateView(
            candidate_id=uuid5(NAMESPACE_URL, f"{patch.id}:{row.candidate_content_hash}"),
            workflow_id=patch.workflow_id,
            committed_revision=base.revision,
            committed_revision_ref=ResourceRefV5(
                id=base.workflow_id,
                version=base.revision,
                content_sha256=base.content_hash,
            ),
            committed_graph=base.graph,
            candidate_graph=candidate_graph,
            pending_patch=patch,
            validation_report=PatchValidationReport.model_validate(row.validation_report),
            diff=self.service.propose_workflow(base, patch).diff,
            content_hash=row.candidate_content_hash,
        )

    def _workflow_candidate(
        self,
        base: WorkflowRevision,
        row: WorkflowPatchV5Record | StageFlowPatchV5Record,
        view: WorkflowCandidateView | StageFlowCandidateView,
    ) -> WorkflowCandidateView:
        if isinstance(view, WorkflowCandidateView):
            return view
        patch = self._patch(row, kind="stage_flow")
        assert isinstance(patch, StageFlowPatch)
        candidate_graph = WorkflowGraphV5.model_validate(row.candidate)
        return WorkflowCandidateView(
            candidate_id=uuid5(NAMESPACE_URL, f"{patch.id}:{row.candidate_content_hash}"),
            workflow_id=patch.workflow_id,
            committed_revision=base.revision,
            committed_revision_ref=ResourceRefV5(
                id=base.workflow_id,
                version=base.revision,
                content_sha256=base.content_hash,
            ),
            committed_graph=base.graph,
            candidate_graph=candidate_graph,
            pending_patch=patch,
            validation_report=PatchValidationReport.model_validate(row.validation_report),
            diff=[],
            content_hash=row.candidate_content_hash,
        )

    @staticmethod
    def _patch(
        row: WorkflowPatchV5Record | StageFlowPatchV5Record, *, kind: PatchKind
    ) -> WorkflowPatch | StageFlowPatch:
        contract = StageFlowPatch if kind == "stage_flow" else WorkflowPatch
        return contract.model_validate(row.patch).model_copy(
            update={"status": PatchStatus(row.status)}
        )

    @staticmethod
    def _revision(row: WorkflowRevisionRecordV5) -> WorkflowRevision:
        return WorkflowRevision(
            id=row.id,
            workspace_id=row.workspace_id,
            workflow_id=row.workflow_id,
            revision=row.revision,
            graph=WorkflowGraphV5.model_validate(row.graph),
            content_hash=row.content_hash,
            created_from_patch_id=row.created_from_patch_id,
            created_by=row.created_by,
            created_at=row.created_at,
        )

    @staticmethod
    def _revision_record(revision: WorkflowRevision) -> WorkflowRevisionRecordV5:
        return WorkflowRevisionRecordV5(
            id=revision.id,
            workspace_id=revision.workspace_id,
            workflow_id=revision.workflow_id,
            revision=revision.revision,
            status=revision.status,
            graph=revision.graph.model_dump(mode="json"),
            content_hash=revision.content_hash,
            created_from_patch_id=revision.created_from_patch_id,
            confirmed_by=revision.created_by,
            confirmed_at=revision.created_at,
            created_by=revision.created_by,
            created_at=revision.created_at,
        )
