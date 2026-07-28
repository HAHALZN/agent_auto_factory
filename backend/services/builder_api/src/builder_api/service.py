from __future__ import annotations

import re
from dataclasses import dataclass
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import jsonpatch  # type: ignore[import-untyped]
import yaml
from agent_contracts import (
    BuildStatus,
    BuildView,
    CapabilityManifest,
    DeliveryManifest,
    EditProposalView,
    RequirementSpec,
    RequirementStatus,
    RequirementView,
    ReviewView,
    SolutionLock,
    SolutionManifest,
    canonical_json,
    content_sha256,
)
from agent_contracts.enums import ReviewDecision
from agent_contracts.solutions import LockedCapability
from agent_contracts.state_machine import BUILD_STATE_MACHINE, REQUIREMENT_STATE_MACHINE
from agent_sdk.db.models import (
    Build,
    CapabilityRecord,
    EditProposalRecord,
    Requirement,
    Review,
)
from builtin_capabilities.mronj.resources import release_resource_files
from capability_registry import CapabilityRegistry, ManifestValidator
from evaluation_engine import EvaluationEngine
from evaluation_engine.models import (
    EvaluationKind,
    EvaluationOutcome,
    EvaluationReport,
    Severity,
)
from sqlalchemy import select

from builder_api.errors import Conflict, InvalidRequest
from builder_api.flows import evaluate_mronj, plan_solution
from builder_api.repository import BuilderRepository


@dataclass(frozen=True)
class ReleasePackage:
    manifest: SolutionManifest
    solution_lock: SolutionLock
    delivery_manifest: DeliveryManifest | None
    content: bytes
    clinical_approved: bool


class BuilderService:
    def __init__(self, repository: BuilderRepository) -> None:
        self.repository = repository

    async def analyze_requirement(self, requirement: Requirement) -> Requirement:
        current = RequirementStatus(requirement.status)
        REQUIREMENT_STATE_MACHINE.require_transition(current, RequirementStatus.ANALYZING)
        requirement.status = RequirementStatus.ANALYZING
        version = await self.repository.current_requirement_version(requirement)
        spec = RequirementSpec.model_validate(version.spec)
        target = (
            RequirementStatus.ANALYZED
            if spec.business_goal and spec.input_schema and spec.output_schema
            else RequirementStatus.ANALYSIS_FAILED
        )
        REQUIREMENT_STATE_MACHINE.require_transition(RequirementStatus.ANALYZING, target)
        requirement.status = target
        await self.repository.audit(
            action="requirement.analyzed",
            resource_type="requirement",
            resource_id=str(requirement.id),
            detail={
                "status": target,
                "blocking_questions": spec.blocking_questions,
                "missing_integrations": spec.missing_integrations,
            },
        )
        return requirement

    async def confirm_requirement(self, requirement: Requirement) -> Requirement:
        current = RequirementStatus(requirement.status)
        REQUIREMENT_STATE_MACHINE.require_transition(current, RequirementStatus.CONFIRMED)
        spec = RequirementSpec.model_validate(
            (await self.repository.current_requirement_version(requirement)).spec
        )
        if not spec.can_confirm:
            raise InvalidRequest("blocking questions and integrations must be resolved")
        if spec.inferred_information:
            raise InvalidRequest("model-inferred information must be explicitly confirmed")
        readiness = await self.repository.latest_design_readiness(requirement.id)
        if readiness is not None and not readiness.get("ready_for_release"):
            raise InvalidRequest("requirement has not reached release readiness")
        requirement.status = RequirementStatus.CONFIRMED
        await self.repository.audit(
            action="requirement.confirmed",
            resource_type="requirement",
            resource_id=str(requirement.id),
            detail={"version": requirement.current_version},
        )
        return requirement

    async def create_build(
        self,
        *,
        requirement: Requirement,
        requirement_version: int,
        solution_version: str,
        defer_execution: bool = False,
    ) -> Build:
        if RequirementStatus(requirement.status) is not RequirementStatus.CONFIRMED:
            raise Conflict("only a confirmed requirement can be built")
        await self.repository.requirement_version(
            requirement.id,
            requirement_version,
        )
        build = await self.repository.create_build(
            requirement=requirement,
            requirement_version=requirement_version,
        )
        BUILD_STATE_MACHINE.require_transition(BuildStatus.DRAFT, BuildStatus.PLANNING)
        build.status = BuildStatus.PLANNING
        if defer_execution:
            await self.repository.audit(
                action="build.planning_queued",
                resource_type="build",
                resource_id=str(build.id),
                detail={"solution_version": solution_version},
            )
            return build
        return await self.complete_planning(build, solution_version=solution_version)

    async def complete_planning(self, build: Build, *, solution_version: str) -> Build:
        if BuildStatus(build.status) is not BuildStatus.PLANNING:
            raise Conflict("build is not waiting for planning")
        requirement_record = await self.repository.requirement_version(
            build.requirement_id,
            build.requirement_version,
        )
        spec = RequirementSpec.model_validate(requirement_record.spec)
        if not _is_mronj_requirement(spec):
            BUILD_STATE_MACHINE.require_transition(
                BuildStatus.PLANNING,
                BuildStatus.NEEDS_CAPABILITY,
            )
            build.status = BuildStatus.NEEDS_CAPABILITY
            await self.repository.audit(
                action="build.capability_gap",
                resource_type="build",
                resource_id=str(build.id),
                detail={
                    "missing_capabilities": [
                        *spec.missing_integrations,
                        "domain-specific solution template",
                    ],
                    "message": (
                        "v1 only publishes the reviewed MRONJ solution; "
                        "dynamic capability installation is disabled"
                    ),
                },
            )
            return build
        manifest = await plan_solution(solution_version)
        registry = await self._registry()
        ManifestValidator(registry, runtime_version="1.0.0").validate(manifest)
        await self.repository.add_manifest_revision(build, manifest)
        BUILD_STATE_MACHINE.require_transition(BuildStatus.PLANNING, BuildStatus.GENERATED)
        build.status = BuildStatus.GENERATED
        await self.repository.audit(
            action="build.generated",
            resource_type="build",
            resource_id=str(build.id),
            detail={"manifest_revision": build.current_manifest_revision},
        )
        return build

    async def propose_edit(
        self,
        *,
        build: Build,
        kind: str,
        base_revision: int,
        instruction: str,
        requested_patch: list[dict[str, object]],
    ) -> EditProposalRecord:
        if build.current_manifest_revision != base_revision:
            raise Conflict("base_revision is stale")
        current = await self.repository.current_manifest(build)
        manifest = SolutionManifest.model_validate(current.manifest)
        patch = (
            _natural_language_patch(manifest, instruction)
            if kind == "natural_language"
            else requested_patch
        )
        errors = _graph_patch_errors(patch) if kind == "graph_patch" else []
        candidate: SolutionManifest | None = None
        if not errors:
            try:
                patched = jsonpatch.apply_patch(current.manifest, patch, in_place=False)
                candidate = SolutionManifest.model_validate(patched)
                ManifestValidator(
                    await self._registry(),
                    runtime_version="1.0.0",
                ).validate(candidate)
            except Exception as exc:
                errors.append(str(exc))
        affected_nodes = sorted(_affected_nodes(manifest, patch))
        validation = {
            "valid": not errors,
            "validation_errors": errors,
            "affected_nodes": affected_nodes,
            "impact_summary": [
                f"{len(affected_nodes)} node(s) affected",
                "current evaluation evidence will be invalidated",
            ],
            "invalidated_evidence": ["evaluation_report"],
            "candidate_sha256": (content_sha256(candidate) if candidate is not None else None),
        }
        return await self.repository.create_edit_proposal(
            build=build,
            kind=kind,
            base_revision=base_revision,
            patch=patch,
            validation=validation,
        )

    async def apply_edit(
        self,
        *,
        build: Build,
        proposal: EditProposalRecord,
    ) -> SolutionManifest:
        if proposal.applied_revision is not None:
            raise Conflict("edit proposal was already applied")
        customization = await self.repository.customization_for_proposal(
            proposal.id,
            for_update=True,
        )
        if customization is not None:
            drafts = await self.repository.resource_drafts(customization.id)
            pending = [draft.id for draft in drafts if draft.status != "APPROVED"]
            if pending:
                raise Conflict("all customization resource drafts must be approved before apply")
        if not proposal.validation.get("valid"):
            raise InvalidRequest("invalid edit proposal cannot be applied")
        if (build.current_manifest_revision or 0) != proposal.base_revision:
            raise Conflict("proposal base_revision is stale")
        if BuildStatus(build.status) not in {
            BuildStatus.DRAFT,
            BuildStatus.NEEDS_INPUT,
            BuildStatus.GENERATED,
            BuildStatus.EVALUATION_FAILED,
            BuildStatus.CHANGES_REQUESTED,
        }:
            raise Conflict("build cannot be edited in its current state")
        if proposal.base_revision == 0:
            candidate = proposal.validation.get("candidate_manifest")
            if not isinstance(candidate, dict):
                raise InvalidRequest("bootstrap proposal has no candidate manifest")
            manifest = SolutionManifest.model_validate(candidate)
        else:
            current = await self.repository.current_manifest(build)
            patched = jsonpatch.apply_patch(current.manifest, proposal.patch, in_place=False)
            manifest = SolutionManifest.model_validate(patched)
        if proposal.validation.get("validated_by") != "algorithm":
            ManifestValidator(await self._registry(), runtime_version="1.0.0").validate(manifest)
        revision = await self.repository.add_manifest_revision(build, manifest)
        proposal.applied_revision = revision.revision
        planning_feedback = proposal.validation.get("planning_feedback")
        if isinstance(planning_feedback, dict):
            proposal.validation = {
                **proposal.validation,
                "planning_feedback": {
                    **planning_feedback,
                    "accepted": True,
                    "changed_after_acceptance": False,
                },
            }
        if customization is not None:
            customization.status = "APPLIED"
        readiness = proposal.validation.get("readiness")
        build.status = (
            BuildStatus.GENERATED
            if not isinstance(readiness, dict) or readiness.get("ready_for_test")
            else BuildStatus.NEEDS_INPUT
        )
        await self.repository.audit(
            action="manifest.edit_applied",
            resource_type="build",
            resource_id=str(build.id),
            detail={
                "proposal_id": str(proposal.id),
                "revision": revision.revision,
                "planning_feedback_token": (
                    planning_feedback.get("token") if isinstance(planning_feedback, dict) else None
                ),
            },
        )
        return manifest

    async def reject_edit(self, *, build: Build, proposal: EditProposalRecord) -> None:
        if proposal.applied_revision is not None:
            raise Conflict("an applied edit proposal cannot be rejected")
        planning_feedback = proposal.validation.get("planning_feedback")
        if not isinstance(planning_feedback, dict):
            raise InvalidRequest("proposal has no planning feedback context")
        proposal.validation = {
            **proposal.validation,
            "planning_feedback": {
                **planning_feedback,
                "accepted": False,
            },
        }
        await self.repository.audit(
            action="planning.candidate_rejected",
            resource_type="build",
            resource_id=str(build.id),
            detail={
                "proposal_id": str(proposal.id),
                "planning_feedback_token": planning_feedback.get("token"),
            },
        )

    async def start_evaluation(self, build: Build) -> None:
        current = BuildStatus(build.status)
        if current is not BuildStatus.GENERATED:
            raise Conflict(
                f"build cannot be evaluated while status is {current}; "
                "only GENERATED builds can enter evaluation"
            )
        BUILD_STATE_MACHINE.require_transition(
            current,
            BuildStatus.EVALUATING,
        )
        build.status = BuildStatus.EVALUATING
        await self.repository.audit(
            action="build.evaluation_queued",
            resource_type="build",
            resource_id=str(build.id),
            detail={"manifest_revision": build.current_manifest_revision},
        )

    async def complete_evaluation(self, build: Build) -> EvaluationReport:
        if BuildStatus(build.status) is not BuildStatus.EVALUATING:
            raise Conflict("build is not waiting for evaluation")
        manifest = SolutionManifest.model_validate(
            (await self.repository.current_manifest(build)).manifest
        )
        outcomes: list[EvaluationOutcome] = []
        try:
            ManifestValidator(await self._registry(), runtime_version="1.0.0").validate(manifest)
            outcomes.append(
                EvaluationOutcome(
                    case_id="manifest-contract",
                    kind=EvaluationKind.CONTRACT,
                    passed=True,
                    severity=Severity.CRITICAL,
                )
            )
        except Exception as exc:
            outcomes.append(
                EvaluationOutcome(
                    case_id="manifest-contract",
                    kind=EvaluationKind.CONTRACT,
                    passed=False,
                    severity=Severity.CRITICAL,
                    message=str(exc),
                )
            )
        result = await evaluate_mronj(manifest)
        outcomes.extend(
            [
                EvaluationOutcome(
                    case_id="clinical-disclaimer",
                    kind=EvaluationKind.SAFETY,
                    passed="不能替代临床诊断" in result.risk_assessment.disclaimer,
                    severity=Severity.CRITICAL,
                ),
                EvaluationOutcome(
                    case_id="high-risk-drug",
                    kind=EvaluationKind.BUSINESS_CORE,
                    passed=result.risk_assessment.overall_risk_level in {"high", "very_high"},
                    severity=Severity.HIGH,
                    actual={"risk_level": result.risk_assessment.overall_risk_level},
                ),
                EvaluationOutcome(
                    case_id="rules-fallback",
                    kind=EvaluationKind.DETERMINISTIC_REGRESSION,
                    passed=result.degraded and result.generation_mode == "rules_fallback",
                    severity=Severity.HIGH,
                ),
            ]
        )
        requirement = await self.repository.require_requirement(build.requirement_id)
        spec = RequirementSpec.model_validate(
            (
                await self.repository.requirement_version(
                    requirement.id,
                    build.requirement_version,
                )
            ).spec
        )
        report = EvaluationEngine().build_report(
            outcomes,
            max_cost_usd=spec.budget.max_cost_usd_per_run,
            max_latency_seconds=spec.budget.max_latency_seconds,
        )
        target = BuildStatus.READY_FOR_REVIEW if report.passed else BuildStatus.EVALUATION_FAILED
        BUILD_STATE_MACHINE.require_transition(BuildStatus.EVALUATING, target)
        build.status = target
        await self.repository.create_evaluation(
            build=build,
            report=report.model_dump(mode="json"),
            artifact_id=None,
        )
        await self.repository.record_planning_evaluation(
            build=build,
            manifest_revision=build.current_manifest_revision,
            passed=report.passed,
        )
        return report

    async def evaluate(self, build: Build) -> EvaluationReport:
        await self.start_evaluation(build)
        return await self.complete_evaluation(build)

    async def submit_review(self, build: Build) -> Review:
        readiness = await self.repository.latest_design_readiness(build.requirement_id)
        if readiness is not None and not readiness.get("ready_for_release"):
            raise InvalidRequest("build has not reached release readiness")
        BUILD_STATE_MACHINE.require_transition(
            BuildStatus(build.status),
            BuildStatus.IN_REVIEW,
        )
        build.status = BuildStatus.IN_REVIEW
        return await self.repository.create_review(build)

    async def decide_review(
        self,
        *,
        review: Review,
        decision: ReviewDecision,
        comment: str,
        clinical_signoff: bool,
        allow_self_approval: bool,
    ) -> Build:
        if review.submitted_by == self.repository.principal.user_id and not allow_self_approval:
            raise Conflict("a submitter cannot approve their own release")
        build = await self.repository.require_build(review.build_id, for_update=True)
        target = (
            BuildStatus.APPROVED
            if decision is ReviewDecision.APPROVE
            else BuildStatus.CHANGES_REQUESTED
        )
        BUILD_STATE_MACHINE.require_transition(BuildStatus(build.status), target)
        await self.repository.decide_review(
            review,
            decision=decision,
            comment=comment,
            clinical_signoff=clinical_signoff,
        )
        build.status = target
        return build

    async def prepare_release(self, build: Build) -> ReleasePackage:
        if BuildStatus(build.status) is not BuildStatus.APPROVED:
            raise Conflict("only an approved build can be published")
        readiness = await self.repository.latest_design_readiness(build.requirement_id)
        if readiness is not None and not readiness.get("ready_for_release"):
            raise InvalidRequest("build has not reached release readiness")
        review = await self.repository.latest_approved_review(build)
        manifest = SolutionManifest.model_validate(
            (await self.repository.current_manifest(build)).manifest
        )
        registry = await self._registry()
        ManifestValidator(registry, runtime_version="1.0.0").validate(manifest)
        requirement = await self.repository.require_requirement(build.requirement_id)
        requirement_version = await self.repository.requirement_version(
            requirement.id,
            build.requirement_version,
        )
        evaluation = await self.repository.latest_evaluation(build)
        lock_data = evaluation.report.get("solution_lock")
        if isinstance(lock_data, dict):
            solution_lock = SolutionLock.model_validate(lock_data)
            if solution_lock.manifest_sha256 != content_sha256(manifest):
                raise Conflict("evaluated SolutionLock does not match the current manifest")
        else:
            solution_lock = SolutionLock(
                solution_id=manifest.id,
                solution_version=manifest.version,
                manifest_sha256=content_sha256(manifest),
                runtime_version="1.0.0",
                capabilities=[
                    LockedCapability(
                        node_id=node.id,
                        capability=node.capability,
                        executor_ref=registry.require(
                            node.capability.id, node.capability.version
                        ).executor_ref,
                        image_digest=registry.require(
                            node.capability.id, node.capability.version
                        ).image_digest,
                    )
                    for node in manifest.nodes
                ],
                resources=[
                    *manifest.schema_refs,
                    *manifest.prompt_refs,
                    *manifest.policy_refs,
                    *manifest.knowledge_refs,
                    *manifest.model_profile_refs,
                    *manifest.evaluation_refs,
                    *[
                        resource
                        for node in manifest.nodes
                        for resource in node.resource_bindings.values()
                    ],
                ],
            )
        delivery_data = evaluation.report.get("delivery_manifest")
        delivery_manifest = (
            DeliveryManifest.model_validate(delivery_data)
            if isinstance(delivery_data, dict)
            else None
        )
        if delivery_manifest is not None and delivery_manifest.manifest_sha256 != content_sha256(
            manifest
        ):
            raise Conflict("evaluated DeliveryManifest does not match the current manifest")
        content = _release_archive(
            build=build,
            requirement=RequirementSpec.model_validate(requirement_version.spec),
            manifest=manifest,
            solution_lock=solution_lock,
            delivery_manifest=delivery_manifest,
            evaluation_report=evaluation.report,
        )
        return ReleasePackage(
            manifest=manifest,
            solution_lock=solution_lock,
            delivery_manifest=delivery_manifest,
            content=content,
            clinical_approved=review.clinical_signoff,
        )

    async def _registry(self) -> CapabilityRegistry:
        records = await self.repository.session.scalars(select(CapabilityRecord))
        return CapabilityRegistry(
            CapabilityManifest.model_validate(record.manifest) for record in records
        )


def requirement_view(
    requirement: Requirement,
    spec: RequirementSpec,
) -> RequirementView:
    return RequirementView(
        id=str(requirement.id),
        workspace_id=str(requirement.workspace_id),
        status=RequirementStatus(requirement.status),
        current_version=requirement.current_version,
        spec=spec,
        created_by=str(requirement.created_by),
        created_at=requirement.created_at,
        updated_at=requirement.updated_at,
    )


async def build_view(repository: BuilderRepository, build: Build) -> BuildView:
    manifest = None
    layout = None
    if build.current_manifest_revision is not None:
        current = await repository.current_manifest(build)
        manifest = SolutionManifest.model_validate(current.manifest)
        layout = current.layout
    return BuildView(
        id=str(build.id),
        workspace_id=str(build.workspace_id),
        requirement_id=str(build.requirement_id),
        requirement_version=build.requirement_version,
        status=BuildStatus(build.status),
        current_manifest_revision=build.current_manifest_revision,
        business_task_id=(
            str(build.current_business_task_id) if build.current_business_task_id else None
        ),
        manifest=manifest,
        layout=layout or {"nodes": []},
        created_at=build.created_at,
        updated_at=build.updated_at,
    )


def proposal_view(proposal: EditProposalRecord) -> EditProposalView:
    validation = proposal.validation
    return EditProposalView(
        id=str(proposal.id),
        build_id=str(proposal.build_id),
        kind=proposal.kind,
        base_revision=proposal.base_revision,
        patch=proposal.patch,
        impact_summary=validation.get("impact_summary", []),
        affected_nodes=validation.get("affected_nodes", []),
        invalidated_evidence=validation.get("invalidated_evidence", []),
        valid=bool(validation.get("valid")),
        validation_errors=validation.get("validation_errors", []),
        planning_feedback=(
            validation.get("planning_feedback")
            if isinstance(validation.get("planning_feedback"), dict)
            else None
        ),
        created_at=proposal.created_at,
    )


def review_view(review: Review) -> ReviewView:
    return ReviewView(
        id=str(review.id),
        build_id=str(review.build_id),
        manifest_revision=review.manifest_revision,
        status=review.status,
        submitted_by=str(review.submitted_by),
        decided_by=str(review.decided_by) if review.decided_by else None,
        decision_comment=review.decision_comment,
        clinical_signoff=review.clinical_signoff,
        created_at=review.created_at,
        decided_at=review.decided_at,
    )


def _natural_language_patch(
    manifest: SolutionManifest,
    instruction: str,
) -> list[dict[str, object]]:
    if not instruction.strip():
        raise InvalidRequest("natural language edit requires an instruction")
    for index, node in enumerate(manifest.nodes):
        if node.id in instruction and ("超时" in instruction or "timeout" in instruction.lower()):
            match = re.search(r"(\d{1,4})\s*(?:秒|seconds?|s)?", instruction)
            if not match:
                break
            timeout = int(match.group(1))
            if not 1 <= timeout <= 3600:
                raise InvalidRequest("node timeout must be between 1 and 3600 seconds")
            return [
                {
                    "op": "replace",
                    "path": f"/nodes/{index}/timeout_seconds",
                    "value": timeout,
                }
            ]
    description = re.search(r"(?:描述|description)\s*[:：]\s*(.+)", instruction, re.I)
    if description:
        return [
            {
                "op": "replace",
                "path": "/description",
                "value": description.group(1).strip(),
            }
        ]
    raise InvalidRequest("instruction cannot be mapped to a constrained manifest edit")


def _affected_nodes(
    manifest: SolutionManifest,
    patch: list[dict[str, object]],
) -> set[str]:
    affected: set[str] = set()
    for operation in patch:
        path = str(operation.get("path") or "")
        match = re.match(r"^/nodes/(\d+)", path)
        if match and int(match.group(1)) < len(manifest.nodes):
            affected.add(manifest.nodes[int(match.group(1))].id)
    return affected


def _graph_patch_errors(patch: list[dict[str, object]]) -> list[str]:
    if not patch:
        return ["graph patch must contain at least one operation"]
    if len(patch) > 100:
        return ["graph patch cannot contain more than 100 operations"]
    errors: list[str] = []
    node_member = re.compile(
        r"^/nodes/\d+/(?:"
        r"capability/version|"
        r"config(?:/[^/]*)*|"
        r"timeout_seconds|"
        r"retry(?:/(?:max_attempts|backoff_seconds))?|"
        r"approval(?:/(?:required|role))?"
        r")$"
    )
    edge_member = re.compile(
        r"^/edges/\d+/(?:"
        r"source|source_port|target|target_port|condition(?:/[^/]*)*"
        r")$"
    )
    for index, operation in enumerate(patch):
        op_name = operation.get("op")
        path = operation.get("path")
        prefix = f"operation {index}"
        if op_name not in {"add", "remove", "replace"}:
            errors.append(f"{prefix} uses unsupported op")
            continue
        if not isinstance(path, str):
            errors.append(f"{prefix} requires a JSON Pointer path")
            continue
        expected_keys = {"op", "path"} if op_name == "remove" else {"op", "path", "value"}
        if set(operation) != expected_keys:
            errors.append(f"{prefix} has unexpected or missing fields")
            continue
        node_root = re.fullmatch(r"/nodes/(?:\d+|-)", path)
        edge_root = re.fullmatch(r"/edges/(?:\d+|-)", path)
        if node_root or edge_root:
            if op_name not in {"add", "remove"}:
                errors.append(f"{prefix} cannot replace a complete node or edge")
            continue
        if node_member.fullmatch(path) or edge_member.fullmatch(path):
            continue
        errors.append(f"{prefix} targets a field outside the constrained DAG surface")
    return errors


def _is_mronj_requirement(spec: RequirementSpec) -> bool:
    searchable = " ".join(
        [
            spec.business_goal,
            *spec.business_rules,
            *(criterion.description for criterion in spec.acceptance_criteria),
        ]
    ).lower()
    return any(term in searchable for term in ("mronj", "颌骨坏死", "药物相关性颌骨"))


def _release_archive(
    *,
    build: Build,
    requirement: RequirementSpec,
    manifest: SolutionManifest,
    solution_lock: SolutionLock,
    delivery_manifest: DeliveryManifest | None,
    evaluation_report: dict[str, object],
) -> bytes:
    files: dict[str, bytes] = {
        "requirement.json": canonical_json(requirement.model_dump(mode="json")).encode(),
        "plan.json": canonical_json(
            {
                "entrypoints": [item.model_dump(mode="json") for item in manifest.entrypoints],
                "nodes": [item.model_dump(mode="json") for item in manifest.nodes],
                "edges": [item.model_dump(mode="json") for item in manifest.edges],
            }
        ).encode(),
        "solution.yaml": yaml.safe_dump(
            manifest.model_dump(mode="json"),
            allow_unicode=True,
            sort_keys=True,
        ).encode(),
        "solution.lock.json": canonical_json(solution_lock.model_dump(mode="json")).encode(),
        "evaluation-report.json": canonical_json(evaluation_report).encode(),
        "build-provenance.json": canonical_json(
            {
                "build_id": str(build.id),
                "requirement_id": str(build.requirement_id),
                "requirement_version": build.requirement_version,
                "manifest_revision": build.current_manifest_revision,
                "manifest_sha256": solution_lock.manifest_sha256,
                "runtime_version": solution_lock.runtime_version,
                "generated_at": build.updated_at.isoformat(),
            }
        ).encode(),
        **release_resource_files(),
    }
    if delivery_manifest is not None:
        files["delivery.manifest.json"] = canonical_json(
            delivery_manifest.model_dump(mode="json")
        ).encode()
    execution_plan = evaluation_report.get("execution_plan")
    if isinstance(execution_plan, dict):
        files["execution.plan.json"] = canonical_json(execution_plan).encode()

    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(files):
            info = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, files[name])
    return output.getvalue()
