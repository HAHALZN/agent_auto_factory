"""PostgreSQL persistence for V5 all-Human builds and releases."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import NAMESPACE_URL, UUID, uuid5

from agent_contracts import (
    ConfirmWorkflowBuildCandidateRequest,
    CreateHumanFirstBuildCandidateRequest,
    ExecutionBinding,
    ExecutionBindingProposal,
    ExecutionPlanSnapshot,
    PublishWorkflowReleaseRequest,
    WorkflowBuildCandidate,
    WorkflowBuildReview,
    WorkflowCompileJobViewV5,
    WorkflowReleaseV5,
    WorkflowRevision,
    content_sha256,
    resource_content_sha256,
)
from agent_sdk.db.v5_models import (
    ExecutionBindingProposalRecordV5,
    ExecutionBindingRecordV5,
    ExecutionPlanSnapshotRecord,
    HumanProviderTemplateRecord,
    WorkflowBuildCandidateRecordV5,
    WorkflowCompileJobRecordV5,
    WorkflowReleaseRecordV5,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_api.v5_human_build import HumanFirstBuildService
from control_api.v5_release_compiler import WorkflowReleasePackageV5, build_v5_release_package


@dataclass(frozen=True)
class PersistedCompileResult:
    job: WorkflowCompileJobViewV5
    package: WorkflowReleasePackageV5 | None


class V5ReleaseRepository:
    def __init__(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        compiler_version: str = "5.0.0",
    ) -> None:
        self.session = session
        self.workspace_id = workspace_id
        self.compiler_version = compiler_version
        self.build = HumanFirstBuildService()

    async def create_candidate(
        self,
        revision: WorkflowRevision,
        request: CreateHumanFirstBuildCandidateRequest,
        *,
        actor_id: UUID,
    ) -> WorkflowBuildCandidate:
        if revision.workspace_id != self.workspace_id:
            raise KeyError("Workflow Revision not found")
        candidate = self.build.create_candidate(revision, request)
        existing = await self.session.get(WorkflowBuildCandidateRecordV5, candidate.id)
        if existing is not None:
            if existing.content_hash != candidate.content_hash:
                raise ValueError("CONTENT_HASH_MISMATCH")
            return _candidate(existing)
        self.session.add(
            WorkflowBuildCandidateRecordV5(
                id=candidate.id,
                workspace_id=self.workspace_id,
                workflow_revision_id=revision.id,
                workflow_revision_hash=revision.content_hash,
                candidate_version=candidate.version,
                status=candidate.status,
                content=candidate.model_dump(mode="json"),
                content_hash=candidate.content_hash,
            )
        )
        for template in candidate.human_provider_templates:
            template_row_id = uuid5(
                NAMESPACE_URL, f"v5:human-template:{template.id}:{template.version}"
            )
            template_row = await self.session.get(HumanProviderTemplateRecord, template_row_id)
            if template_row is None:
                self.session.add(
                    HumanProviderTemplateRecord(
                        id=template_row_id,
                        workspace_id=self.workspace_id,
                        template_key=template.id,
                        version=template.version,
                        status="ACTIVE",
                        action_contract_sha256=template.action_contract_ref.content_sha256,
                        template=template.model_dump(mode="json"),
                        content_sha256=template.content_sha256,
                        created_by=actor_id,
                    )
                )
            elif (
                template_row.workspace_id != self.workspace_id
                or template_row.content_sha256 != template.content_sha256
            ):
                raise ValueError("CONTENT_HASH_MISMATCH")
        for item in candidate.actions:
            proposal = item.proposal
            self.session.add(
                ExecutionBindingProposalRecordV5(
                    id=proposal.id,
                    workspace_id=self.workspace_id,
                    build_candidate_id=candidate.id,
                    stage_id=item.stage_id,
                    action_id=item.action_id,
                    proposal_version=proposal.version,
                    status=proposal.status,
                    proposal=proposal.model_dump(mode="json"),
                    content_hash=proposal.content_hash,
                )
            )
        await self.session.flush()
        return candidate

    async def candidate(
        self, candidate_id: UUID, *, for_update: bool = False
    ) -> WorkflowBuildCandidate:
        statement = select(WorkflowBuildCandidateRecordV5).where(
            WorkflowBuildCandidateRecordV5.workspace_id == self.workspace_id,
            WorkflowBuildCandidateRecordV5.id == candidate_id,
        )
        if for_update:
            statement = statement.with_for_update()
        row = await self.session.scalar(statement)
        if row is None:
            raise KeyError("Build Candidate not found")
        return _candidate(row)

    async def review(self, candidate_id: UUID) -> WorkflowBuildReview:
        return self.build.review(await self.candidate(candidate_id))

    async def confirm(
        self,
        candidate_id: UUID,
        request: ConfirmWorkflowBuildCandidateRequest,
        *,
        actor_id: UUID,
        confirmed_at: datetime,
    ) -> WorkflowBuildCandidate:
        row = await self.session.scalar(
            select(WorkflowBuildCandidateRecordV5)
            .where(
                WorkflowBuildCandidateRecordV5.workspace_id == self.workspace_id,
                WorkflowBuildCandidateRecordV5.id == candidate_id,
            )
            .with_for_update()
        )
        if row is None:
            raise KeyError("Build Candidate not found")
        candidate = _candidate(row)
        if candidate.status == "CONFIRMED":
            if (
                candidate.id == request.candidate_id
                and candidate.content_hash == request.candidate_content_hash
            ):
                return candidate
            raise ValueError("CONTENT_HASH_MISMATCH")
        confirmed = self.build.confirm(
            candidate,
            request,
            actor_id=actor_id,
            confirmed_at=confirmed_at,
        )
        row.status = confirmed.status
        row.content = confirmed.model_dump(mode="json")
        row.confirmed_by = actor_id
        row.confirmed_at = confirmed_at
        for item in confirmed.actions:
            proposal_row = await self.session.get(
                ExecutionBindingProposalRecordV5, item.proposal.id
            )
            if proposal_row is None:
                raise KeyError("Execution Binding Proposal not found")
            proposal_row.status = "CONFIRMED"
            proposal_row.confirmed_by = actor_id
            proposal_row.confirmed_at = confirmed_at
            binding = _binding(item.proposal)
            binding_row = await self.session.get(ExecutionBindingRecordV5, binding.id)
            if binding_row is None:
                self.session.add(
                    ExecutionBindingRecordV5(
                        id=binding.id,
                        workspace_id=self.workspace_id,
                        build_candidate_id=confirmed.id,
                        stage_id=binding.stage_id,
                        action_id=binding.action_id,
                        version=binding.version,
                        strategy=binding.strategy,
                        binding=binding.model_dump(mode="json"),
                        content_hash=binding.content_hash,
                        created_by=actor_id,
                    )
                )
            elif (
                binding_row.workspace_id != self.workspace_id
                or binding_row.content_hash != binding.content_hash
            ):
                raise ValueError("CONTENT_HASH_MISMATCH")
        await self.session.flush()
        return confirmed

    async def compile(
        self,
        revision: WorkflowRevision,
        candidate_id: UUID,
        request: PublishWorkflowReleaseRequest,
        *,
        actor_id: UUID,
        published_at: datetime | None = None,
    ) -> PersistedCompileResult:
        if candidate_id != request.build_candidate_id:
            raise ValueError("CONTENT_HASH_MISMATCH")
        candidate = await self.candidate(candidate_id, for_update=True)
        if revision.workspace_id != self.workspace_id:
            raise KeyError("Workflow Revision not found")
        job_key = content_sha256(
            {
                "workflow_revision_hash": request.workflow_revision_hash,
                "build_candidate_hash": request.build_candidate_hash,
                "requested_version": request.requested_version,
                "idempotency_key": request.idempotency_key,
            }
        )
        existing = await self.session.scalar(
            select(WorkflowCompileJobRecordV5).where(
                WorkflowCompileJobRecordV5.workspace_id == self.workspace_id,
                WorkflowCompileJobRecordV5.idempotency_key == job_key,
            )
        )
        if existing is not None:
            return PersistedCompileResult(job=_compile_job(existing), package=None)
        now = published_at or datetime.now(UTC)
        package = build_v5_release_package(
            revision,
            candidate,
            request,
            compiler_version=self.compiler_version,
            published_by=actor_id,
            published_at=now,
        )
        release = package.release
        duplicate = await self.session.scalar(
            select(WorkflowReleaseRecordV5).where(
                WorkflowReleaseRecordV5.workspace_id == self.workspace_id,
                WorkflowReleaseRecordV5.workflow_revision_id == revision.id,
                WorkflowReleaseRecordV5.version == release.version,
            )
        )
        if duplicate is not None:
            if duplicate.package_sha256 != release.package_sha256:
                raise ValueError("IDEMPOTENCY_CONFLICT")
            job = await self._completed_job_for_release(
                duplicate,
                request=request,
                revision=revision,
                candidate=candidate,
                actor_id=actor_id,
                now=now,
                job_key=job_key,
            )
            return PersistedCompileResult(job=job, package=None)
        snapshot = package.snapshot
        self.session.add(
            ExecutionPlanSnapshotRecord(
                id=UUID(snapshot.id),
                workspace_id=self.workspace_id,
                workflow_revision_id=revision.id,
                workflow_revision_hash=revision.content_hash,
                build_candidate_id=candidate.id,
                build_candidate_hash=candidate.content_hash,
                snapshot_version=snapshot.version,
                content=snapshot.model_dump(mode="json"),
                content_hash=snapshot.content_sha256,
                created_by=actor_id,
                created_at=snapshot.created_at,
            )
        )
        self.session.add(
            WorkflowReleaseRecordV5(
                id=release.id,
                workspace_id=self.workspace_id,
                version=release.version,
                workflow_revision_id=revision.id,
                workflow_revision_version=revision.revision,
                workflow_revision_hash=revision.content_hash,
                build_candidate_id=candidate.id,
                build_candidate_hash=candidate.content_hash,
                build_candidate_version=candidate.version,
                snapshot_id=UUID(snapshot.id),
                snapshot_hash=snapshot.content_sha256,
                snapshot_version=snapshot.version,
                manifest=release.manifest,
                manifest_hash=release.manifest_hash,
                package_sha256=release.package_sha256,
                object_key=release.object_key,
                compiler_version=release.compiler_version,
                status=release.status,
                published_by=actor_id,
                published_at=now,
            )
        )
        job = await self._completed_job_for_release(
            release,
            request=request,
            revision=revision,
            candidate=candidate,
            actor_id=actor_id,
            now=now,
            job_key=job_key,
        )
        return PersistedCompileResult(job=job, package=package)

    async def _completed_job_for_release(
        self,
        release: WorkflowReleaseRecordV5 | WorkflowReleaseV5,
        *,
        request: PublishWorkflowReleaseRequest,
        revision: WorkflowRevision,
        candidate: WorkflowBuildCandidate,
        actor_id: UUID,
        now: datetime,
        job_key: str,
    ) -> WorkflowCompileJobViewV5:
        job_id = uuid5(NAMESPACE_URL, f"v5:compile-job:{job_key}")
        row = WorkflowCompileJobRecordV5(
            id=job_id,
            workspace_id=self.workspace_id,
            build_candidate_id=request.build_candidate_id,
            build_candidate_hash=request.build_candidate_hash,
            build_candidate_version=candidate.version,
            workflow_revision_id=request.workflow_revision_id,
            workflow_revision_hash=request.workflow_revision_hash,
            workflow_revision_version=revision.revision,
            requested_version=request.requested_version,
            compiler_version=self.compiler_version,
            idempotency_key=job_key,
            status="SUCCEEDED",
            attempts=1,
            available_at=now,
            result_release_id=release.id,
            requested_by=actor_id,
        )
        self.session.add(row)
        await self.session.flush()
        return _compile_job(row)

    async def compile_job(self, job_id: UUID) -> WorkflowCompileJobViewV5:
        row = await self.session.scalar(
            select(WorkflowCompileJobRecordV5).where(
                WorkflowCompileJobRecordV5.workspace_id == self.workspace_id,
                WorkflowCompileJobRecordV5.id == job_id,
            )
        )
        if row is None:
            raise KeyError("Workflow Compile Job not found")
        return _compile_job(row)

    async def release(self, release_id: UUID) -> WorkflowReleaseV5:
        row = await self.session.scalar(
            select(WorkflowReleaseRecordV5).where(
                WorkflowReleaseRecordV5.workspace_id == self.workspace_id,
                WorkflowReleaseRecordV5.id == release_id,
            )
        )
        if row is None:
            raise KeyError("Workflow Release not found")
        return _release(row)

    async def snapshot(self, snapshot_id: UUID) -> ExecutionPlanSnapshot:
        row = await self.session.scalar(
            select(ExecutionPlanSnapshotRecord).where(
                ExecutionPlanSnapshotRecord.workspace_id == self.workspace_id,
                ExecutionPlanSnapshotRecord.id == snapshot_id,
            )
        )
        if row is None:
            raise KeyError("Execution Plan Snapshot not found")
        return ExecutionPlanSnapshot.model_validate(row.content)


def _candidate(row: WorkflowBuildCandidateRecordV5) -> WorkflowBuildCandidate:
    return WorkflowBuildCandidate.model_validate(row.content).model_copy(
        update={
            "status": row.status,
            "confirmed_by": row.confirmed_by,
            "confirmed_at": row.confirmed_at,
        }
    )


def _binding(proposal: ExecutionBindingProposal) -> ExecutionBinding:
    binding = ExecutionBinding(
        id=uuid5(NAMESPACE_URL, f"v5:binding:{proposal.id}:{proposal.content_hash}"),
        version=proposal.version,
        stage_id=proposal.stage_id,
        action_id=proposal.action_id,
        action_contract_ref=proposal.action_contract_ref,
        strategy=proposal.strategy,
        human_template_ref=proposal.human_template_ref,
        capability_binding_refs=proposal.capability_binding_refs,
        fallback_order=proposal.fallback_order,
        limits=proposal.limits,
        governance_policy_ref=proposal.governance_policy_ref,
        action_validator_refs=proposal.action_validator_refs,
        stage_validator_refs=proposal.stage_validator_refs,
        content_hash="0" * 64,
    )
    return binding.model_copy(update={"content_hash": resource_content_sha256(binding)})


def _compile_job(row: WorkflowCompileJobRecordV5) -> WorkflowCompileJobViewV5:
    return WorkflowCompileJobViewV5(
        id=row.id,
        workflow_revision_ref={
            "id": str(row.workflow_revision_id),
            "version": row.workflow_revision_version,
            "content_sha256": row.workflow_revision_hash,
        },
        build_candidate_ref={
            "id": str(row.build_candidate_id),
            "version": row.build_candidate_version,
            "content_sha256": row.build_candidate_hash,
        },
        requested_version=row.requested_version,
        compiler_version=row.compiler_version,
        status=row.status,
        attempts=row.attempts,
        available_at=row.available_at,
        lease_expires_at=row.lease_expires_at,
        claimed_by=row.claimed_by,
        result_release_id=row.result_release_id,
        error=row.error,
    )


def _release(row: WorkflowReleaseRecordV5) -> WorkflowReleaseV5:
    return WorkflowReleaseV5(
        id=row.id,
        version=row.version,
        workflow_revision_ref={
            "id": str(row.workflow_revision_id),
            "version": row.workflow_revision_version,
            "content_sha256": row.workflow_revision_hash,
        },
        build_candidate_ref={
            "id": str(row.build_candidate_id),
            "version": row.build_candidate_version,
            "content_sha256": row.build_candidate_hash,
        },
        snapshot_ref={
            "id": str(row.snapshot_id),
            "version": row.snapshot_version,
            "content_sha256": row.snapshot_hash,
        },
        manifest=row.manifest,
        manifest_hash=row.manifest_hash,
        package_sha256=row.package_sha256,
        object_key=row.object_key,
        compiler_version=row.compiler_version,
        status=row.status,
        published_by=row.published_by,
        published_at=row.published_at,
    )
