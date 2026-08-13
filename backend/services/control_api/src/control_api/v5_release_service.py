"""Application service for the V5 all-Human build and release lifecycle."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import NAMESPACE_URL, UUID, uuid5

from agent_contracts import (
    ConfirmWorkflowBuildCandidateRequest,
    CreateHumanFirstBuildCandidateRequest,
    ExecutionPlanSnapshot,
    PublishWorkflowReleaseRequest,
    V5ErrorCode,
    V5ErrorDetail,
    WorkflowBuildCandidate,
    WorkflowBuildReview,
    WorkflowCompileJobViewV5,
    WorkflowReleaseV5,
    WorkflowRevision,
    content_sha256,
)

from control_api.v5_human_build import HumanFirstBuildService
from control_api.v5_release_compiler import (
    WorkflowReleasePackageV5,
    build_v5_release_package,
)


class V5ReleaseEngine:
    def __init__(self, *, compiler_version: str = "5.0.0") -> None:
        self.compiler_version = compiler_version
        self.revisions: dict[UUID, WorkflowRevision] = {}
        self.candidates: dict[UUID, WorkflowBuildCandidate] = {}
        self.reviews: dict[UUID, WorkflowBuildReview] = {}
        self.jobs: dict[UUID, WorkflowCompileJobViewV5] = {}
        self.snapshots: dict[UUID, ExecutionPlanSnapshot] = {}
        self.releases: dict[UUID, WorkflowReleaseV5] = {}
        self.packages: dict[UUID, WorkflowReleasePackageV5] = {}
        self._job_keys: dict[str, UUID] = {}
        self.build = HumanFirstBuildService()

    def register_revision(self, revision: WorkflowRevision) -> None:
        existing = self.revisions.get(revision.id)
        if existing is not None and existing.content_hash != revision.content_hash:
            raise ValueError("CONTENT_HASH_MISMATCH")
        self.revisions[revision.id] = revision

    def create_candidate(
        self,
        request: CreateHumanFirstBuildCandidateRequest,
    ) -> WorkflowBuildCandidate:
        try:
            revision = self.revisions[request.workflow_revision_id]
        except KeyError as exc:
            raise KeyError("Workflow Revision not found") from exc
        candidate = self.build.create_candidate(revision, request)
        existing = self.candidates.get(candidate.id)
        if existing is not None:
            return existing
        self.candidates[candidate.id] = candidate
        self.reviews[candidate.id] = self.build.review(candidate)
        return candidate

    def review(self, candidate_id: UUID) -> WorkflowBuildReview:
        try:
            return self.reviews[candidate_id]
        except KeyError as exc:
            raise KeyError("Build Candidate not found") from exc

    def confirm(
        self,
        candidate_id: UUID,
        request: ConfirmWorkflowBuildCandidateRequest,
        *,
        actor_id: UUID,
        confirmed_at: datetime,
    ) -> WorkflowBuildCandidate:
        try:
            candidate = self.candidates[candidate_id]
        except KeyError as exc:
            raise KeyError("Build Candidate not found") from exc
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
        self.candidates[candidate_id] = confirmed
        return confirmed

    def compile(
        self,
        candidate_id: UUID,
        request: PublishWorkflowReleaseRequest,
        *,
        actor_id: UUID,
        published_at: datetime | None = None,
    ) -> WorkflowCompileJobViewV5:
        if candidate_id != request.build_candidate_id:
            raise ValueError("CONTENT_HASH_MISMATCH")
        try:
            candidate = self.candidates[candidate_id]
            revision = self.revisions[request.workflow_revision_id]
        except KeyError as exc:
            raise KeyError("Release compile source not found") from exc
        job_key = content_sha256(
            {
                "workflow_revision_hash": request.workflow_revision_hash,
                "build_candidate_hash": request.build_candidate_hash,
                "requested_version": request.requested_version,
                "idempotency_key": request.idempotency_key,
            }
        )
        existing_id = self._job_keys.get(job_key)
        if existing_id is not None:
            return self.jobs[existing_id]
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
        for existing in self.releases.values():
            if (
                existing.workflow_revision_ref == release.workflow_revision_ref
                and existing.version == release.version
                and existing.package_sha256 != release.package_sha256
            ):
                raise ValueError("IDEMPOTENCY_CONFLICT")
        self.releases[release.id] = release
        self.snapshots[UUID(package.snapshot.id)] = package.snapshot
        self.packages[release.id] = package
        job_id = uuid5(NAMESPACE_URL, f"v5:compile-job:{job_key}")
        job = WorkflowCompileJobViewV5(
            id=job_id,
            workflow_revision_ref=release.workflow_revision_ref,
            build_candidate_ref=release.build_candidate_ref,
            requested_version=request.requested_version,
            compiler_version=self.compiler_version,
            status="SUCCEEDED",
            attempts=1,
            available_at=now,
            result_release_id=release.id,
        )
        self.jobs[job_id] = job
        self._job_keys[job_key] = job_id
        return job

    def compile_job(self, job_id: UUID) -> WorkflowCompileJobViewV5:
        try:
            return self.jobs[job_id]
        except KeyError as exc:
            raise KeyError("Workflow Compile Job not found") from exc

    def release(self, release_id: UUID) -> WorkflowReleaseV5:
        try:
            return self.releases[release_id]
        except KeyError as exc:
            raise KeyError("Workflow Release not found") from exc

    def snapshot(self, snapshot_id: UUID) -> ExecutionPlanSnapshot:
        try:
            return self.snapshots[snapshot_id]
        except KeyError as exc:
            raise KeyError("Execution Plan Snapshot not found") from exc

    @staticmethod
    def failure_job(
        request: PublishWorkflowReleaseRequest,
        *,
        message: str,
        compiler_version: str,
    ) -> WorkflowCompileJobViewV5:
        now = datetime.now(UTC)
        return WorkflowCompileJobViewV5(
            id=uuid5(NAMESPACE_URL, f"v5:compile-failure:{request.idempotency_key}"),
            workflow_revision_ref={
                "id": str(request.workflow_revision_id),
                "version": 1,
                "content_sha256": request.workflow_revision_hash,
            },
            build_candidate_ref={
                "id": str(request.build_candidate_id),
                "version": 1,
                "content_sha256": request.build_candidate_hash,
            },
            requested_version=request.requested_version,
            compiler_version=compiler_version,
            status="FAILED",
            attempts=1,
            available_at=now,
            error=V5ErrorDetail(
                code=V5ErrorCode.VALIDATION_FAILED,
                message=message,
            ),
        )
