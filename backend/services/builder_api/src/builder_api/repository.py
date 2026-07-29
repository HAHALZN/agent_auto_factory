from __future__ import annotations

from datetime import UTC, datetime
from typing import cast
from uuid import UUID

from agent_contracts import (
    BlockSubgraphDraft,
    BuildStatus,
    CustomerCustomizationRequest,
    RequirementSpec,
    RequirementStatus,
    SolutionBlueprint,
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
    BlockSubgraphRevisionRecord,
    BlueprintRevisionRecord,
    Build,
    CustomizationRequestRecord,
    Deployment,
    DesignMessage,
    EditProposalRecord,
    EvaluationRecord,
    ManifestRevisionRecord,
    PublishedSolution,
    Requirement,
    RequirementVersionRecord,
    ResourceDraftRecord,
    ResourceVersionRecord,
    Review,
)
from sqlalchemy import func, select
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
            construction_state={
                "phase": "PROPOSE_BLUEPRINT",
                "blueprint_revision": 0,
            },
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

    async def add_design_message(
        self,
        *,
        build: Build,
        role: str,
        content: str,
        requirement_version: int,
        manifest_revision: int,
        business_task_id: UUID | None = None,
        blueprint_revision: int = 0,
        block_id: str | None = None,
        block_revision: int | None = None,
    ) -> DesignMessage:
        next_sequence = (
            await self.session.scalar(
                select(func.coalesce(func.max(DesignMessage.sequence), 0) + 1).where(
                    DesignMessage.build_id == build.id
                )
            )
            or 1
        )
        message = DesignMessage(
            workspace_id=self.principal.workspace_id,
            build_id=build.id,
            sequence=next_sequence,
            role=role,
            content=content,
            business_task_id=business_task_id,
            requirement_version=requirement_version,
            manifest_revision=manifest_revision,
            blueprint_revision=blueprint_revision,
            block_id=block_id,
            block_revision=block_revision,
            created_by=self.principal.user_id,
        )
        self.session.add(message)
        await self.session.flush()
        return message

    async def design_messages(
        self,
        build_id: UUID,
        *,
        limit: int | None = None,
    ) -> list[DesignMessage]:
        await self.require_build(build_id)
        statement = (
            select(DesignMessage)
            .where(DesignMessage.build_id == build_id)
            .order_by(DesignMessage.sequence)
        )
        if limit is not None:
            statement = statement.limit(limit)
        return list((await self.session.scalars(statement)).all())

    async def require_design_message(self, message_id: UUID) -> DesignMessage:
        message = await self.session.scalar(
            select(DesignMessage).where(DesignMessage.id == message_id)
        )
        if message is None:
            raise ResourceNotFound("design message not found")
        return message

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
        *,
        layout: JsonObject | None = None,
    ) -> ManifestRevisionRecord:
        if layout is None and build.current_manifest_revision is not None:
            current = await self.current_manifest(build)
            layout = current.layout
        revision = (build.current_manifest_revision or 0) + 1
        record = ManifestRevisionRecord(
            workspace_id=self.principal.workspace_id,
            build_id=build.id,
            revision=revision,
            manifest=manifest.model_dump(mode="json"),
            layout=layout or {"nodes": []},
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

    async def update_current_layout(
        self,
        build: Build,
        layout: JsonObject,
    ) -> ManifestRevisionRecord:
        record = await self.current_manifest(build)
        record.layout = layout
        await self.audit(
            action="manifest.layout_updated",
            resource_type="build",
            resource_id=str(build.id),
            detail={"revision": record.revision},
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

    async def current_blueprint(self, build: Build) -> BlueprintRevisionRecord:
        if build.current_blueprint_revision is None:
            raise ResourceNotFound("build has no blueprint")
        record = await self.session.scalar(
            select(BlueprintRevisionRecord).where(
                BlueprintRevisionRecord.build_id == build.id,
                BlueprintRevisionRecord.revision == build.current_blueprint_revision,
            )
        )
        if record is None:
            raise ResourceNotFound("blueprint revision not found")
        return record

    async def add_blueprint_revision(
        self,
        build: Build,
        blueprint: SolutionBlueprint,
    ) -> BlueprintRevisionRecord:
        revision = (build.current_blueprint_revision or 0) + 1
        record = BlueprintRevisionRecord(
            workspace_id=self.principal.workspace_id,
            build_id=build.id,
            revision=revision,
            blueprint=blueprint.model_dump(mode="json"),
            content_sha256=content_sha256(blueprint),
            created_by=self.principal.user_id,
        )
        self.session.add(record)
        build.current_blueprint_revision = revision
        await self.audit(
            action="blueprint.revision_created",
            resource_type="build",
            resource_id=str(build.id),
            detail={"blueprint_revision": revision},
            after=record.blueprint,
        )
        await self.session.flush()
        return record

    async def current_block_subgraphs(self, build: Build) -> list[BlockSubgraphRevisionRecord]:
        records = list(
            (
                await self.session.scalars(
                    select(BlockSubgraphRevisionRecord)
                    .where(BlockSubgraphRevisionRecord.build_id == build.id)
                    .order_by(
                        BlockSubgraphRevisionRecord.block_id,
                        BlockSubgraphRevisionRecord.revision.desc(),
                    )
                )
            ).all()
        )
        latest: dict[str, BlockSubgraphRevisionRecord] = {}
        for record in records:
            latest.setdefault(record.block_id, record)
        return [latest[key] for key in sorted(latest)]

    async def current_block_subgraph(
        self,
        build: Build,
        block_id: str,
    ) -> BlockSubgraphRevisionRecord | None:
        record = await self.session.scalar(
            select(BlockSubgraphRevisionRecord)
            .where(
                BlockSubgraphRevisionRecord.build_id == build.id,
                BlockSubgraphRevisionRecord.block_id == block_id,
            )
            .order_by(BlockSubgraphRevisionRecord.revision.desc())
            .limit(1)
        )
        return record

    async def block_subgraph_revision(
        self,
        build: Build,
        block_id: str,
        revision: int,
    ) -> BlockSubgraphRevisionRecord | None:
        record = await self.session.scalar(
            select(BlockSubgraphRevisionRecord).where(
                BlockSubgraphRevisionRecord.build_id == build.id,
                BlockSubgraphRevisionRecord.block_id == block_id,
                BlockSubgraphRevisionRecord.revision == revision,
            )
        )
        return record

    async def add_block_subgraph_revision(
        self,
        build: Build,
        draft: BlockSubgraphDraft,
        *,
        status: str = "DRAFT",
    ) -> BlockSubgraphRevisionRecord:
        current = await self.current_block_subgraph(build, draft.block_id)
        revision = (current.revision if current else 0) + 1
        persisted = draft.model_copy(update={"revision": revision})
        record = BlockSubgraphRevisionRecord(
            workspace_id=self.principal.workspace_id,
            build_id=build.id,
            block_id=draft.block_id,
            revision=revision,
            subgraph=persisted.model_dump(mode="json"),
            content_sha256=content_sha256(persisted),
            status=status,
            created_by=self.principal.user_id,
        )
        self.session.add(record)
        await self.audit(
            action="block_subgraph.revision_created",
            resource_type="build",
            resource_id=str(build.id),
            detail={"block_id": draft.block_id, "block_revision": revision},
            after=record.subgraph,
        )
        await self.session.flush()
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

    async def create_customization_request(
        self,
        *,
        build: Build,
        request: CustomerCustomizationRequest,
    ) -> CustomizationRequestRecord:
        record = CustomizationRequestRecord(
            workspace_id=self.principal.workspace_id,
            build_id=build.id,
            status="PENDING",
            request=request.model_dump(mode="json"),
            decision=None,
            proposal_id=None,
            business_task_id=None,
            retry_count=0,
            error=None,
            created_by=self.principal.user_id,
        )
        self.session.add(record)
        await self.session.flush()
        await self.audit(
            action="customization.request_created",
            resource_type="customization_request",
            resource_id=str(record.id),
            detail={"build_id": str(build.id), "base_revision": request.base_revision},
        )
        return record

    async def require_customization_request(
        self,
        build_id: UUID,
        request_id: UUID,
        *,
        for_update: bool = False,
    ) -> CustomizationRequestRecord:
        statement = select(CustomizationRequestRecord).where(
            CustomizationRequestRecord.id == request_id,
            CustomizationRequestRecord.build_id == build_id,
        )
        if for_update:
            statement = statement.with_for_update()
        record = await self.session.scalar(statement)
        if record is None:
            raise ResourceNotFound("customization request not found")
        return record

    async def bind_customization_task(
        self,
        record: CustomizationRequestRecord,
        task_id: UUID,
    ) -> None:
        if record.business_task_id not in {None, task_id}:
            raise Conflict("customization request is already bound to another task")
        record.business_task_id = task_id
        record.status = "ANALYZING"
        record.error = None
        await self.session.flush()

    async def resource_drafts(
        self,
        customization_request_id: UUID,
    ) -> list[ResourceDraftRecord]:
        return list(
            (
                await self.session.scalars(
                    select(ResourceDraftRecord)
                    .where(ResourceDraftRecord.customization_request_id == customization_request_id)
                    .order_by(ResourceDraftRecord.created_at)
                )
            ).all()
        )

    async def require_resource_draft(
        self,
        build_id: UUID,
        draft_id: UUID,
        *,
        for_update: bool = False,
    ) -> ResourceDraftRecord:
        statement = select(ResourceDraftRecord).where(
            ResourceDraftRecord.id == draft_id,
            ResourceDraftRecord.build_id == build_id,
        )
        if for_update:
            statement = statement.with_for_update()
        draft = await self.session.scalar(statement)
        if draft is None:
            raise ResourceNotFound("resource draft not found")
        return draft

    async def customization_for_proposal(
        self,
        proposal_id: UUID,
        *,
        for_update: bool = False,
    ) -> CustomizationRequestRecord | None:
        statement = select(CustomizationRequestRecord).where(
            CustomizationRequestRecord.proposal_id == proposal_id
        )
        if for_update:
            statement = statement.with_for_update()
        return cast(
            CustomizationRequestRecord | None,
            await self.session.scalar(statement),
        )

    async def approve_resource_draft(
        self,
        draft: ResourceDraftRecord,
        *,
        approve: bool,
        comment: str,
    ) -> ResourceDraftRecord:
        if draft.status != "PENDING_APPROVAL":
            raise Conflict("resource draft has already been decided")
        draft.status = "APPROVED" if approve else "REJECTED"
        draft.approved_by = self.principal.user_id
        draft.approval_comment = comment
        if approve:
            existing = await self.session.scalar(
                select(ResourceVersionRecord).where(
                    ResourceVersionRecord.workspace_id == self.principal.workspace_id,
                    ResourceVersionRecord.resource_id == draft.resource_id,
                    ResourceVersionRecord.version == draft.proposed_version,
                )
            )
            if existing is None:
                self.session.add(
                    ResourceVersionRecord(
                        workspace_id=self.principal.workspace_id,
                        resource_id=draft.resource_id,
                        resource_type=draft.resource_type,
                        version=draft.proposed_version,
                        content=draft.content,
                        content_sha256=draft.content_sha256,
                        status="VERIFIED",
                        source_draft_id=draft.id,
                        created_by=self.principal.user_id,
                    )
                )
            elif existing.content_sha256 != draft.content_sha256:
                raise Conflict("resource version exists with different content")
        await self.audit(
            action=("resource_draft.approved" if approve else "resource_draft.rejected"),
            resource_type="resource_draft",
            resource_id=str(draft.id),
            detail={"comment": comment},
        )
        await self.session.flush()
        return draft

    async def latest_design_readiness(
        self,
        requirement_id: UUID,
    ) -> JsonObject | None:
        proposal = await self.session.scalar(
            select(EditProposalRecord)
            .join(Build, Build.id == EditProposalRecord.build_id)
            .where(
                Build.requirement_id == requirement_id,
                EditProposalRecord.kind.in_(("design_turn", "design_turn_readiness")),
            )
            .order_by(EditProposalRecord.created_at.desc())
            .limit(1)
        )
        if proposal is None:
            return None
        readiness = proposal.validation.get("readiness")
        return readiness if isinstance(readiness, dict) else None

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

    async def record_planning_evaluation(
        self,
        *,
        build: Build,
        manifest_revision: int,
        passed: bool,
    ) -> None:
        """Attach test feedback to the candidate that created this revision.

        The JSON payload keeps the first release lightweight while retaining a
        durable, auditable record suitable for a later ranking-materialization
        job.
        """
        proposal = await self.session.scalar(
            select(EditProposalRecord)
            .where(
                EditProposalRecord.build_id == build.id,
                EditProposalRecord.applied_revision == manifest_revision,
            )
            .order_by(EditProposalRecord.created_at.desc())
            .limit(1)
        )
        if proposal is None:
            return
        planning_feedback = proposal.validation.get("planning_feedback")
        if not isinstance(planning_feedback, dict):
            return
        proposal.validation = {
            **proposal.validation,
            "planning_feedback": {
                **planning_feedback,
                "evaluation_passed": passed,
            },
        }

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

    async def published_solution_for_build(self, build: Build) -> PublishedSolution:
        manifest = SolutionManifest.model_validate((await self.current_manifest(build)).manifest)
        release = await self.session.scalar(
            select(PublishedSolution).where(
                PublishedSolution.solution_id == manifest.id,
                PublishedSolution.version == manifest.version,
            )
        )
        if release is None:
            raise ResourceNotFound("published solution not found for build")
        return release

    async def published_solution_manifests(self, *, limit: int = 50) -> list[SolutionManifest]:
        """Return immutable, workspace-scoped workflow seeds for design planning."""
        releases = await self.session.scalars(
            select(PublishedSolution)
            .where(PublishedSolution.workspace_id == self.principal.workspace_id)
            .order_by(PublishedSolution.created_at.desc())
            .limit(limit)
        )
        return [SolutionManifest.model_validate(release.manifest) for release in releases]

    async def published_planning_context(
        self,
        *,
        limit: int = 50,
    ) -> tuple[list[SolutionManifest], dict[str, float]]:
        """Return released graphs plus smoothed reliability from planning feedback.

        The statistics remain rule-based in this release: acceptance and
        evaluation each contribute one bounded observation, with a neutral
        Beta(1, 1) prior so newly released workflows are neither promoted nor
        permanently excluded.
        """
        manifests = await self.published_solution_manifests(limit=limit)
        feedback_records = await self.session.scalars(
            select(EditProposalRecord)
            .where(EditProposalRecord.workspace_id == self.principal.workspace_id)
            .order_by(EditProposalRecord.created_at.desc())
            .limit(500)
        )
        observations: dict[str, list[float]] = {}
        for proposal in feedback_records:
            feedback = proposal.validation.get("planning_feedback")
            candidate = proposal.validation.get("candidate_manifest")
            if not isinstance(feedback, dict) or not isinstance(candidate, dict):
                continue
            candidate_id = candidate.get("id")
            candidate_version = candidate.get("version")
            if not isinstance(candidate_id, str) or not isinstance(candidate_version, str):
                continue
            values = observations.setdefault(f"{candidate_id}@{candidate_version}", [])
            for field in ("accepted", "evaluation_passed", "run_succeeded"):
                value = feedback.get(field)
                if isinstance(value, bool):
                    values.append(1.0 if value else 0.0)
        reliability = {
            f"{manifest.id}@{manifest.version}": (
                (1.0 + sum(observations.get(f"{manifest.id}@{manifest.version}", [])))
                / (2.0 + len(observations.get(f"{manifest.id}@{manifest.version}", [])))
            )
            for manifest in manifests
        }
        return manifests, reliability

    async def release_artifact(self, artifact_id: UUID) -> Artifact:
        artifact = await self.session.scalar(select(Artifact).where(Artifact.id == artifact_id))
        if artifact is None:
            raise ResourceNotFound("release artifact not found")
        return artifact

    async def create_deployment(
        self,
        *,
        build: Build,
        release: PublishedSolution,
        name: str,
        exposure: str,
        endpoint: str,
        replicas: int,
        max_concurrency: int,
        auth_policy: str,
    ) -> Deployment:
        deployment = Deployment(
            workspace_id=self.principal.workspace_id,
            build_id=build.id,
            solution_id=release.solution_id,
            solution_version=release.version,
            release_artifact_id=release.artifact_id,
            release_artifact_sha256=release.artifact_sha256,
            name=name,
            exposure=exposure,
            endpoint=endpoint,
            status="QUEUED",
            replicas=replicas,
            max_concurrency=max_concurrency,
            auth_policy=auth_policy,
            health_detail={},
            created_by=self.principal.user_id,
        )
        self.session.add(deployment)
        await self.session.flush()
        await self.audit(
            action="deployment.created",
            resource_type="deployment",
            resource_id=str(deployment.id),
            detail={
                "build_id": str(build.id),
                "solution_id": release.solution_id,
                "solution_version": release.version,
                "release_artifact_sha256": release.artifact_sha256,
                "endpoint": endpoint,
            },
        )
        return deployment

    async def require_deployment(
        self,
        deployment_id: UUID,
        *,
        for_update: bool = False,
    ) -> Deployment:
        statement = select(Deployment).where(Deployment.id == deployment_id)
        if for_update:
            statement = statement.with_for_update()
        deployment = await self.session.scalar(statement)
        if deployment is None:
            raise ResourceNotFound("deployment not found")
        return deployment

    async def list_deployments(self, *, build_id: UUID | None = None) -> list[Deployment]:
        statement = select(Deployment).order_by(Deployment.created_at.desc())
        if build_id is not None:
            statement = statement.where(Deployment.build_id == build_id)
        return list((await self.session.scalars(statement)).all())

    async def set_deployment_state(
        self,
        deployment: Deployment,
        *,
        status: str,
        image_ref: str | None = None,
        image_digest: str | None = None,
        container_name: str | None = None,
        health_detail: JsonObject | None = None,
        failure_detail: str | None = None,
        endpoint: str | None = None,
    ) -> Deployment:
        deployment.status = status
        if image_ref is not None:
            deployment.image_ref = image_ref
        if image_digest is not None:
            deployment.image_digest = image_digest
        if container_name is not None:
            deployment.container_name = container_name
        if health_detail is not None:
            deployment.health_detail = health_detail
        if endpoint is not None:
            deployment.endpoint = endpoint
        deployment.failure_detail = failure_detail
        await self.audit(
            action="deployment.state_changed",
            resource_type="deployment",
            resource_id=str(deployment.id),
            detail={"status": status, "failure_detail": failure_detail},
        )
        await self.session.flush()
        return deployment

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
