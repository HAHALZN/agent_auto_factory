"""Pure V5 Snapshot and deterministic release package compiler."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from io import BytesIO
from uuid import NAMESPACE_URL, UUID, uuid5
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from agent_contracts import (
    ActionExecutionPlan,
    ExecutionBinding,
    ExecutionPlanSnapshot,
    HumanGateExecutionPlan,
    LockedProviderCandidate,
    LockedProviderResources,
    PublishWorkflowReleaseRequest,
    ResourceRefV5,
    WorkflowBuildCandidate,
    WorkflowReleaseV5,
    WorkflowRevision,
    WorkflowTopologySnapshot,
    canonical_json,
    content_sha256,
    resource_content_sha256,
)
from pydantic import BaseModel

from control_api.v5_automatic_snapshot import (
    locked_candidates_from_proposal,
    locked_resources_from_proposal,
)
from control_api.v5_human_build import (
    action_contract_ref,
    ordinary_actions,
    resource_ref,
    revision_ref,
)

FIXED_COMPILE_INSTANT = datetime(2026, 8, 12, tzinfo=UTC)
HUMAN_TASK_CENTER_EXECUTOR_REF = ResourceRefV5(
    id="human.task-center", version=1, content_sha256="c" * 64
)


class CompileRejected(ValueError):
    pass


@dataclass(frozen=True)
class WorkflowReleasePackageV5:
    release: WorkflowReleaseV5
    snapshot: ExecutionPlanSnapshot
    content: bytes
    package_sha256: str


def validate_compile_inputs(
    revision: WorkflowRevision,
    candidate: WorkflowBuildCandidate,
    request: PublishWorkflowReleaseRequest,
) -> None:
    actual = (
        revision.id,
        revision.content_hash,
        candidate.id,
        candidate.content_hash,
    )
    expected = (
        request.workflow_revision_id,
        request.workflow_revision_hash,
        request.build_candidate_id,
        request.build_candidate_hash,
    )
    if actual != expected:
        raise CompileRejected("CONTENT_HASH_MISMATCH")
    if revision.status != "CONFIRMED":
        raise CompileRejected("INVALID_STATE_TRANSITION")
    if candidate.status != "CONFIRMED":
        raise CompileRejected("BUILD_CANDIDATE_NOT_CONFIRMED")
    if revision.content_hash != resource_content_sha256(revision.graph):
        raise CompileRejected("CONTENT_HASH_MISMATCH")
    if candidate.content_hash != resource_content_sha256(candidate):
        raise CompileRejected("CONTENT_HASH_MISMATCH")
    if (
        candidate.workflow_revision_ref.id != str(revision.id)
        or candidate.workflow_revision_ref.version != revision.revision
        or candidate.workflow_revision_ref.content_sha256 != revision.content_hash
    ):
        raise CompileRejected("CONTENT_HASH_MISMATCH")
    validate_build_coverage(revision, candidate)


def validate_human_first_coverage(
    revision: WorkflowRevision, candidate: WorkflowBuildCandidate
) -> None:
    if any(
        item.proposal.strategy != "HUMAN_PRIMARY" or item.coverage != "HUMAN_COVERED"
        for item in candidate.actions
    ):
        raise CompileRejected("HUMAN_BINDING_INVALID")
    validate_build_coverage(revision, candidate)


def validate_build_coverage(revision: WorkflowRevision, candidate: WorkflowBuildCandidate) -> None:
    source_actions = ordinary_actions(revision)
    expected = {(stage.id, action.id) for stage, action in source_actions}
    actual = {(item.stage_id, item.action_id) for item in candidate.actions}
    if len(actual) != len(candidate.actions) or actual != expected:
        raise CompileRejected("HUMAN_COVERAGE_INCOMPLETE")
    gates = {node.id for node in revision.graph.nodes if node.kind == "HUMAN_GATE"}
    if set(candidate.human_gate_ids) != gates or gates.intersection(
        item.action_id for item in candidate.actions
    ):
        raise CompileRejected("HUMAN_GATE_BINDING_FORBIDDEN")
    templates = {_ref_key(resource_ref(item)): item for item in candidate.human_provider_templates}
    if len(templates) != len(candidate.human_provider_templates):
        raise CompileRejected("DUPLICATE_HUMAN_TEMPLATE")
    used_templates: set[tuple[str, int, str]] = set()
    by_key = {(stage.id, action.id): action for stage, action in source_actions}
    for item in candidate.actions:
        proposal = item.proposal
        action = by_key[(item.stage_id, item.action_id)]
        contract_ref = action_contract_ref(action.contract)
        common_invalid = (
            item.action_contract_ref != contract_ref
            or proposal.action_contract_ref != contract_ref
            or proposal.stage_id != item.stage_id
            or proposal.action_id != item.action_id
            or proposal.human_template_ref is None
            or proposal.content_hash != resource_content_sha256(proposal)
            or item.coverage != proposal.resolution_outcome
            or item.coverage in {"GAP", "POLICY_BLOCKED"}
            or proposal.action_validator_refs
            != [criterion.validator_ref for criterion in action.contract.acceptance]
        )
        if common_invalid:
            raise CompileRejected("HUMAN_BINDING_INVALID")
        assert proposal.human_template_ref is not None
        if proposal.strategy == "HUMAN_PRIMARY":
            if proposal.capability_binding_refs or item.coverage != "HUMAN_COVERED":
                raise CompileRejected("HUMAN_BINDING_INVALID")
        else:
            expected_strategies = (
                {"AGENT_WITH_HUMAN_FALLBACK"}
                if item.coverage == "COMPOSABLE"
                else {"HUMAN_ASSISTED", "AUTO_WITH_HUMAN_FALLBACK"}
            )
            if proposal.strategy not in expected_strategies or not proposal.capability_binding_refs:
                raise CompileRejected("AUTOMATIC_BINDING_INVALID")
            try:
                locked_candidates_from_proposal(proposal)
                locked_resources_from_proposal(proposal)
            except ValueError as exc:
                raise CompileRejected(str(exc)) from exc
        template = templates.get(_ref_key(proposal.human_template_ref))
        stage = next(
            source_stage
            for source_stage, source_action in source_actions
            if source_stage.id == item.stage_id and source_action.id == item.action_id
        )
        if (
            template is None
            or template.action_contract_ref != contract_ref
            or template.content_sha256 != resource_content_sha256(template)
            or proposal.stage_validator_refs
            != [criterion.validator_ref for criterion in stage.acceptance]
        ):
            raise CompileRejected("HUMAN_TEMPLATE_INVALID")
        used_templates.add(_ref_key(proposal.human_template_ref))
    if used_templates != set(templates):
        raise CompileRejected("EXTRA_HUMAN_TEMPLATE")


def compile_execution_snapshot(
    revision: WorkflowRevision,
    candidate: WorkflowBuildCandidate,
    *,
    compiler_version: str,
) -> ExecutionPlanSnapshot:
    validate_build_coverage(revision, candidate)
    candidate_by_key = {(item.stage_id, item.action_id): item for item in candidate.actions}
    templates = {_ref_key(resource_ref(item)): item for item in candidate.human_provider_templates}
    action_plans: list[ActionExecutionPlan] = []
    locked_provider_resources: list[LockedProviderResources] = []
    human_tasks: list[dict[str, object]] = []
    for stage, action in ordinary_actions(revision):
        item = candidate_by_key[(stage.id, action.id)]
        proposal = item.proposal
        assert proposal.human_template_ref is not None
        template = templates[_ref_key(proposal.human_template_ref)]
        binding = _confirmed_binding(proposal)
        if proposal.strategy == "HUMAN_PRIMARY":
            locked_candidates = [
                LockedProviderCandidate(
                    ordinal=0,
                    provider_ref=resource_ref(template),
                    executor_ref=HUMAN_TASK_CENTER_EXECUTOR_REF,
                    governance_policy_ref=proposal.governance_policy_ref,
                    timeout_seconds=min(template.sla_seconds, 3_600),
                    max_attempts=1,
                )
            ]
            fallback_order = [0]
        else:
            locked_candidates = locked_candidates_from_proposal(proposal)
            locked_provider_resources.extend(locked_resources_from_proposal(proposal))
            fallback_order = proposal.fallback_order
        action_plans.append(
            ActionExecutionPlan(
                stage_id=stage.id,
                action_id=action.id,
                action_contract_ref=action_contract_ref(action.contract),
                execution_binding_ref=resource_ref(binding),
                strategy=proposal.strategy,
                resolution_outcome=proposal.resolution_outcome,
                candidates=locked_candidates,
                human_template_ref=resource_ref(template),
                fallback_order=fallback_order,
                action_validator_refs=proposal.action_validator_refs,
                stage_validator_refs=proposal.stage_validator_refs,
            )
        )
        human_tasks.append(
            {
                "kind": "ACTION_WORK",
                "stage_id": stage.id,
                "action_id": action.id,
                "template_ref": resource_ref(template).model_dump(mode="json"),
                "template": template.model_dump(mode="json"),
            }
        )
    human_gates: list[HumanGateExecutionPlan] = []
    for node in revision.graph.nodes:
        if node.kind != "HUMAN_GATE":
            continue
        human_gates.append(
            HumanGateExecutionPlan(
                gate_id=node.id,
                title=node.title,
                instructions=node.instructions,
                decision_schema=node.decision_schema,
                routes=node.routes,
            )
        )
        human_tasks.append(
            {
                "kind": "GATE_DECISION",
                "gate_id": node.id,
                "routes": node.routes,
            }
        )
    stages = [node.stage for node in revision.graph.nodes if node.kind == "STAGE"]
    topology = WorkflowTopologySnapshot(
        entrypoint_id=revision.graph.entrypoints[0].id,
        start_node_id=revision.graph.entrypoints[0].start_node,
        nodes=[node.model_dump(mode="json") for node in revision.graph.nodes],
        edges=[edge.model_dump(mode="json") for edge in revision.graph.edges],
        stages=stages,
        human_gates=human_gates,
    )
    workflow_validators = sorted(
        {
            _ref_key(criterion.validator_ref): criterion.validator_ref
            for stage in stages
            for criterion in stage.acceptance
        }.values(),
        key=lambda ref: (ref.id, ref.version, ref.content_sha256),
    )
    snapshot = ExecutionPlanSnapshot(
        id=str(uuid5(NAMESPACE_URL, f"{revision.content_hash}:{candidate.content_hash}")),
        version=1,
        workflow_revision_ref=revision_ref(revision),
        build_candidate_ref=resource_ref(candidate),
        workflow_topology=topology,
        action_plans=action_plans,
        locked_provider_resources=locked_provider_resources,
        human_tasks=human_tasks,
        workflow_validator_refs=workflow_validators,
        compiler_version=compiler_version,
        created_at=FIXED_COMPILE_INSTANT,
        content_sha256="0" * 64,
    )
    return snapshot.model_copy(update={"content_sha256": resource_content_sha256(snapshot)})


def build_v5_release_package(
    revision: WorkflowRevision,
    candidate: WorkflowBuildCandidate,
    request: PublishWorkflowReleaseRequest,
    *,
    compiler_version: str,
    published_by: UUID,
    published_at: datetime,
) -> WorkflowReleasePackageV5:
    validate_compile_inputs(revision, candidate, request)
    snapshot = compile_execution_snapshot(revision, candidate, compiler_version=compiler_version)
    execution_coverage = (
        "HUMAN_ONLY"
        if all(item.proposal.strategy == "HUMAN_PRIMARY" for item in candidate.actions)
        else "PARTIALLY_AUTOMATED"
    )
    manifest = {
        "schema_version": "workflow-release.manifest.v5",
        "version": request.requested_version,
        "compiler_version": compiler_version,
        "execution_coverage": execution_coverage,
        "workflow_revision_ref": revision_ref(revision).model_dump(mode="json"),
        "build_candidate_ref": resource_ref(candidate).model_dump(mode="json"),
        "snapshot_ref": resource_ref(snapshot).model_dump(mode="json"),
    }
    values: dict[str, BaseModel | dict[str, object]] = {
        "build/candidate.json": candidate,
        "release/manifest.json": manifest,
        "snapshot/execution-plan.json": snapshot,
        "workflow/revision.json": revision,
    }
    for resource in snapshot.locked_provider_resources:
        values[
            "snapshot/resources/"
            f"{resource.stage_id}/{resource.action_id}/{resource.candidate_ordinal}.json"
        ] = resource
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(values):
            _write_json(archive, name, values[name])
    content = buffer.getvalue()
    package_sha256 = hashlib.sha256(content).hexdigest()
    release_id = uuid5(
        NAMESPACE_URL,
        (f"v5:release:{revision.id}:{candidate.id}:{request.requested_version}:{package_sha256}"),
    )
    release = WorkflowReleaseV5(
        id=release_id,
        version=request.requested_version,
        workflow_revision_ref=revision_ref(revision),
        build_candidate_ref=resource_ref(candidate),
        snapshot_ref=resource_ref(snapshot),
        manifest=manifest,
        manifest_hash=content_sha256(manifest),
        package_sha256=package_sha256,
        object_key=(
            f"v5/releases/{revision.workflow_id}/{request.requested_version}/{package_sha256}.zip"
        ),
        compiler_version=compiler_version,
        status="PUBLISHED",
        published_by=published_by,
        published_at=published_at,
    )
    return WorkflowReleasePackageV5(
        release=release,
        snapshot=snapshot,
        content=content,
        package_sha256=package_sha256,
    )


def _confirmed_binding(proposal) -> ExecutionBinding:  # type: ignore[no-untyped-def]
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


def _write_json(
    archive: ZipFile,
    name: str,
    value: BaseModel | dict[str, object],
) -> None:
    info = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = ZIP_DEFLATED
    info.create_system = 3
    info.external_attr = 0o644 << 16
    archive.writestr(info, canonical_json(value).encode("utf-8"))


def _ref_key(ref: ResourceRefV5) -> tuple[str, int, str]:
    return ref.id, ref.version, ref.content_sha256
