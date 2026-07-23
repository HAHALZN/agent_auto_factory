from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from agent_contracts import (
    BuildStatus,
    RequirementSpec,
    RequirementStatus,
    SolutionLock,
    SolutionManifest,
    content_sha256,
)
from agent_contracts.base import JsonObject
from agent_contracts.enums import ReviewDecision
from agent_sdk.auth import Principal
from agent_sdk.db.models import (
    Artifact,
    AuditLog,
    Build,
    EditProposalRecord,
    EvaluationRecord,
    ManifestRevisionRecord,
    PublishedSolution,
    Requirement,
    RequirementVersionRecord,
    Review,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from builder_api.errors import Conflict, ResourceNotFound


class BuilderRepository:
    def __init__(self, session: AsyncSession, principal: Principal) -> None:
        self.session = session
        self.principal = principal

    async def create_requirement(self, spec: RequirementSpec) -> Requirement:
        requirement = Requirement(
            workspace_id=self.principal.workspace_id,
            status=RequirementStatus.DRAFT,
            current_version=1,
            created_by=self.principal.user_id,
        )
        self.session.add(requirement)
        await self.session.flush()
        self.session.add(
            RequirementVersionRecord(
                workspace_id=self.principal.workspace_id,
                requirement_id=requirement.id,
                version=1,
                spec=spec.model_dump(mode="json"),
                change_summary="Initial requirement",
                created_by=self.principal.user_id,
            )
        )
        await self.audit(
            action="requirement.created",
            resource_type="requirement",
            resource_id=str(requirement.id),
            after=spec.model_dump(mode="json"),
        )
        await self.session.flush()
        return requirement

    async def require_requirement(self, requirement_id: UUID) -> Requirement:
        requirement = await self.session.scalar(
            select(Requirement).where(Requirement.id == requirement_id)
        )
        if requirement is None:
            raise ResourceNotFound("requirement not found")
        return requirement

    async def requirement_version(
        self,
        requirement_id: UUID,
        version: int,
    ) -> RequirementVersionRecord:
        record = await self.session.scalar(
            select(RequirementVersionRecord).where(
                RequirementVersionRecord.requirement_id == requirement_id,
                RequirementVersionRecord.version == version,
            )
        )
        if record is None:
            raise ResourceNotFound("requirement version not found")
        return record

    async def current_requirement_version(
        self,
        requirement: Requirement,
    ) -> RequirementVersionRecord:
        return await self.requirement_version(requirement.id, requirement.current_version)

    async def add_requirement_version(
        self,
        requirement: Requirement,
        *,
        base_version: int,
        spec: RequirementSpec,
        change_summary: str,
    ) -> RequirementVersionRecord:
        if requirement.current_version != base_version:
            raise Conflict(
                f"base_version {base_version} is stale; current is {requirement.current_version}"
            )
        before = (await self.current_requirement_version(requirement)).spec
        version = base_version + 1
        record = RequirementVersionRecord(
            workspace_id=self.principal.workspace_id,
            requirement_id=requirement.id,
            version=version,
            spec=spec.model_dump(mode="json"),
            change_summary=change_summary,
            created_by=self.principal.user_id,
        )
        self.session.add(record)
        requirement.current_version = version
        requirement.status = RequirementStatus.DRAFT
        await self.audit(
            action="requirement.version_created",
            resource_type="requirement",
            resource_id=str(requirement.id),
            before=before,
            after=record.spec,
            detail={"version": version, "change_summary": change_summary},
        )
        await self.session.flush()
        return record

    async def create_build(
        self,
        *,
        requirement: Requirement,
        requirement_version: int,
    ) -> Build:
        build = Build(
            workspace_id=self.principal.workspace_id,
            requirement_id=requirement.id,
            requirement_version=requirement_version,
            status=BuildStatus.DRAFT,
            submitted_by=None,
        )
        self.session.add(build)
        await self.session.flush()
        await self.audit(
            action="build.created",
            resource_type="build",
            resource_id=str(build.id),
            detail={
                "requirement_id": str(requirement.id),
                "requirement_version": requirement_version,
            },
        )
        return build

    async def require_build(self, build_id: UUID, *, for_update: bool = False) -> Build:
        statement = select(Build).where(Build.id == build_id)
        if for_update:
            statement = statement.with_for_update()
        build = await self.session.scalar(statement)
        if build is None:
            raise ResourceNotFound("build not found")
        return build

    async def add_manifest_revision(
        self,
        build: Build,
        manifest: SolutionManifest,
    ) -> ManifestRevisionRecord:
        revision = (build.current_manifest_revision or 0) + 1
        record = ManifestRevisionRecord(
            workspace_id=self.principal.workspace_id,
            build_id=build.id,
            revision=revision,
            manifest=manifest.model_dump(mode="json"),
            content_sha256=content_sha256(manifest),
            created_by=self.principal.user_id,
        )
        self.session.add(record)
        build.current_manifest_revision = revision
        await self.audit(
            action="manifest.revision_created",
            resource_type="build",
            resource_id=str(build.id),
            after=record.manifest,
            detail={"revision": revision},
        )
        await self.session.flush()
        return record

    async def current_manifest(self, build: Build) -> ManifestRevisionRecord:
        if build.current_manifest_revision is None:
            raise ResourceNotFound("build has no manifest")
        record = await self.session.scalar(
            select(ManifestRevisionRecord).where(
                ManifestRevisionRecord.build_id == build.id,
                ManifestRevisionRecord.revision == build.current_manifest_revision,
            )
        )
        if record is None:
            raise ResourceNotFound("manifest revision not found")
        return record

    async def manifest_revisions(self, build_id: UUID) -> list[ManifestRevisionRecord]:
        await self.require_build(build_id)
        return list(
            (
                await self.session.scalars(
                    select(ManifestRevisionRecord)
                    .where(ManifestRevisionRecord.build_id == build_id)
                    .order_by(ManifestRevisionRecord.revision)
                )
            ).all()
        )

    async def create_edit_proposal(
        self,
        *,
        build: Build,
        kind: str,
        base_revision: int,
        patch: list[JsonObject],
        validation: JsonObject,
    ) -> EditProposalRecord:
        proposal = EditProposalRecord(
            workspace_id=self.principal.workspace_id,
            build_id=build.id,
            kind=kind,
            base_revision=base_revision,
            patch=patch,
            validation=validation,
            created_by=self.principal.user_id,
        )
        self.session.add(proposal)
        await self.audit(
            action="manifest.edit_proposed",
            resource_type="build",
            resource_id=str(build.id),
            detail={"kind": kind, "base_revision": base_revision},
        )
        await self.session.flush()
        return proposal

    async def require_edit_proposal(
        self,
        build_id: UUID,
        proposal_id: UUID,
    ) -> EditProposalRecord:
        proposal = await self.session.scalar(
            select(EditProposalRecord).where(
                EditProposalRecord.id == proposal_id,
                EditProposalRecord.build_id == build_id,
            )
        )
        if proposal is None:
            raise ResourceNotFound("edit proposal not found")
        return proposal

    async def create_evaluation(
        self,
        *,
        build: Build,
        report: JsonObject,
        artifact_id: UUID | None,
    ) -> EvaluationRecord:
        evaluation = EvaluationRecord(
            workspace_id=self.principal.workspace_id,
            build_id=build.id,
            manifest_revision=build.current_manifest_revision,
            status="PASSED" if report.get("passed") else "FAILED",
            report=report,
            artifact_id=artifact_id,
        )
        self.session.add(evaluation)
        await self.audit(
            action="build.evaluated",
            resource_type="build",
            resource_id=str(build.id),
            detail={
                "manifest_revision": build.current_manifest_revision,
                "passed": bool(report.get("passed")),
            },
        )
        await self.session.flush()
        return evaluation

    async def attach_evaluation_artifact(
        self,
        *,
        build: Build,
        artifact_id: UUID,
    ) -> EvaluationRecord:
        evaluation = await self.session.scalar(
            select(EvaluationRecord)
            .where(
                EvaluationRecord.build_id == build.id,
                EvaluationRecord.manifest_revision == build.current_manifest_revision,
            )
            .order_by(EvaluationRecord.created_at.desc())
        )
        if evaluation is None:
            raise ResourceNotFound("evaluation not found")
        evaluation.artifact_id = artifact_id
        return evaluation

    async def latest_evaluation(self, build: Build) -> EvaluationRecord:
        evaluation = await self.session.scalar(
            select(EvaluationRecord)
            .where(
                EvaluationRecord.build_id == build.id,
                EvaluationRecord.manifest_revision == build.current_manifest_revision,
            )
            .order_by(EvaluationRecord.created_at.desc())
        )
        if evaluation is None:
            raise ResourceNotFound("current manifest has no evaluation report")
        return evaluation

    async def create_review(self, build: Build) -> Review:
        review = Review(
            workspace_id=self.principal.workspace_id,
            build_id=build.id,
            manifest_revision=build.current_manifest_revision,
            status="PENDING",
            submitted_by=self.principal.user_id,
        )
        self.session.add(review)
        build.submitted_by = self.principal.user_id
        await self.audit(
            action="review.submitted",
            resource_type="build",
            resource_id=str(build.id),
            detail={"manifest_revision": build.current_manifest_revision},
        )
        await self.session.flush()
        return review

    async def require_review(self, review_id: UUID, *, for_update: bool = False) -> Review:
        statement = select(Review).where(Review.id == review_id)
        if for_update:
            statement = statement.with_for_update()
        review = await self.session.scalar(statement)
        if review is None:
            raise ResourceNotFound("review not found")
        return review

    async def latest_approved_review(self, build: Build) -> Review:
        review = await self.session.scalar(
            select(Review)
            .where(
                Review.build_id == build.id,
                Review.manifest_revision == build.current_manifest_revision,
                Review.status == "APPROVED",
            )
            .order_by(Review.decided_at.desc())
        )
        if review is None:
            raise Conflict("current manifest revision has no approved review")
        return review

    async def decide_review(
        self,
        review: Review,
        *,
        decision: ReviewDecision,
        comment: str,
        clinical_signoff: bool,
    ) -> None:
        if review.status != "PENDING":
            raise Conflict("review is already decided")
        review.status = "APPROVED" if decision is ReviewDecision.APPROVE else "CHANGES_REQUESTED"
        review.decided_by = self.principal.user_id
        review.decision_comment = comment
        review.clinical_signoff = clinical_signoff
        review.decided_at = datetime.now(UTC)
        await self.audit(
            action="review.decided",
            resource_type="build",
            resource_id=str(review.build_id),
            detail={
                "review_id": str(review.id),
                "decision": decision,
                "clinical_signoff": clinical_signoff,
            },
        )

    async def create_release_artifact(
        self,
        *,
        artifact_id: UUID,
        object_key: str,
        filename: str,
        size_bytes: int,
        sha256: str,
    ) -> Artifact:
        artifact = Artifact(
            id=artifact_id,
            workspace_id=self.principal.workspace_id,
            object_key=object_key,
            filename=filename,
            content_type="application/json",
            size_bytes=size_bytes,
            sha256=sha256,
            sensitivity="internal",
            created_by=self.principal.user_id,
        )
        self.session.add(artifact)
        await self.session.flush()
        return artifact

    async def publish(
        self,
        *,
        build: Build,
        manifest: SolutionManifest,
        solution_lock: SolutionLock,
        artifact: Artifact,
        clinical_approved: bool,
    ) -> PublishedSolution:
        existing = await self.session.scalar(
            select(PublishedSolution).where(
                PublishedSolution.solution_id == manifest.id,
                PublishedSolution.version == manifest.version,
            )
        )
        if existing is not None:
            raise Conflict("solution version is already published and immutable")
        release = PublishedSolution(
            workspace_id=self.principal.workspace_id,
            solution_id=manifest.id,
            version=manifest.version,
            manifest=manifest.model_dump(mode="json"),
            solution_lock=solution_lock.model_dump(mode="json"),
            artifact_id=artifact.id,
            artifact_sha256=artifact.sha256,
            clinical_approved=clinical_approved,
            published_by=self.principal.user_id,
        )
        self.session.add(release)
        await self.audit(
            action="solution.published",
            resource_type="build",
            resource_id=str(build.id),
            after=manifest.model_dump(mode="json"),
            detail={
                "solution_id": manifest.id,
                "version": manifest.version,
                "clinical_approved": clinical_approved,
                "artifact_sha256": artifact.sha256,
            },
        )
        await self.session.flush()
        return release

    async def build_events(self, build_id: UUID) -> list[AuditLog]:
        await self.require_build(build_id)
        return list(
            (
                await self.session.scalars(
                    select(AuditLog)
                    .where(
                        AuditLog.resource_type == "build",
                        AuditLog.resource_id == str(build_id),
                    )
                    .order_by(AuditLog.occurred_at)
                )
            ).all()
        )

    async def audit(
        self,
        *,
        action: str,
        resource_type: str,
        resource_id: str,
        before: JsonObject | None = None,
        after: JsonObject | None = None,
        detail: JsonObject | None = None,
    ) -> None:
        self.session.add(
            AuditLog(
                workspace_id=self.principal.workspace_id,
                actor_user_id=self.principal.user_id,
                action=action,
                resource_type=resource_type,
                resource_id=resource_id,
                before_sha256=content_sha256(before) if before is not None else None,
                after_sha256=content_sha256(after) if after is not None else None,
                detail=detail or {},
            )
        )
