from __future__ import annotations

import hashlib
import io
import zipfile
from dataclasses import dataclass
from typing import Any

from agent_contracts import (
    AgentDraftRevision,
    DependencyLock,
    EvaluationReport,
    canonical_json,
    content_sha256,
)
from workflow_core import ExecutionPlan, ExecutionPlanCompiler, GraphValidator


@dataclass(frozen=True)
class AgentReleasePackage:
    content: bytes
    manifest_sha256: str
    package_sha256: str
    execution_plans: dict[str, dict[str, ExecutionPlan]]


def validate_approved_revision(
    revision: AgentDraftRevision,
    *,
    expected_revision: int,
    expected_content_hash: str,
) -> None:
    if revision.revision != expected_revision:
        raise ValueError("stale revision: the approved revision number has changed")
    if revision.content_hash != expected_content_hash:
        raise ValueError("stale revision: the approved content hash has changed")
    if revision.status != "approved":
        raise ValueError("agent draft revision is not approved")
    if revision.content_hash != content_sha256(revision.proposal):
        raise ValueError("stale revision: proposal content does not match its hash")


def build_agent_release_package(
    revision: AgentDraftRevision,
    *,
    version: str,
    dependency_locks: list[DependencyLock],
    evaluation_report: EvaluationReport,
    compiler_version: str,
) -> AgentReleasePackage:
    validate_approved_revision(
        revision,
        expected_revision=revision.revision,
        expected_content_hash=revision.content_hash,
    )
    proposal = revision.proposal
    if proposal.pending_decisions:
        raise ValueError("cannot compile an Agent proposal with pending decisions")
    if proposal.validation_errors:
        raise ValueError("cannot compile an Agent proposal with validation errors")
    if not evaluation_report.passed:
        raise ValueError("Agent release evaluation did not pass")
    if any(decision.decision != "allowed" for decision in proposal.risk_decisions):
        raise ValueError("all Agent risk decisions must be allowed before release")
    _validate_dependency_locks(revision, dependency_locks)

    graph_validator = GraphValidator()
    plan_compiler = ExecutionPlanCompiler(graph_validator)
    execution_plans: dict[str, dict[str, ExecutionPlan]] = {}
    for draft in sorted(proposal.workflow_drafts, key=lambda item: item.id):
        if draft.pending_decision is not None or draft.validation_errors:
            raise ValueError(f"workflow {draft.id} is not ready for compilation")
        execution_plans[draft.id] = {}
        graph_entrypoints: list[Any] = list(draft.graph.entrypoints)
        for graph_entrypoint in sorted(graph_entrypoints, key=lambda item: item.id):
            available = frozenset(
                f"input.{field}"
                for field in (graph_entrypoint.input_schema.get("required") or [])
            )
            graph_validator.validate(
                draft.graph,
                available_fact_keys=available,
                raise_on_error=True,
            )
            execution_plans[draft.id][graph_entrypoint.id] = plan_compiler.compile(
                draft.graph,
                entrypoint_id=graph_entrypoint.id,
                available_fact_keys=available,
            )

    manifest = {
        "schema_version": "agent.release.v2",
        "agent_id": proposal.agent.id,
        "version": version,
        "approved_revision_id": revision.id,
        "approved_revision": revision.revision,
        "approved_content_hash": revision.content_hash,
        "compiler_version": compiler_version,
        "scenario_ids": [item.id for item in proposal.scenarios],
        "workflow_ids": [item.id for item in proposal.workflow_drafts],
        "entrypoint_ids": [item.id for item in proposal.entrypoints],
        "dependency_lock_hash": content_sha256(
            {"locks": [item.model_dump(mode="json") for item in dependency_locks]}
        ),
        "evaluation_report_hash": content_sha256(evaluation_report),
    }
    manifest_sha256 = content_sha256(manifest)
    metadata = {
        "schema_version": "agent.release.metadata.v2",
        "manifest_sha256": manifest_sha256,
        "compiler_version": compiler_version,
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        _write_json(archive, "agent/manifest.json", manifest)
        _write_json(archive, "agent/capability-tree.json", proposal.capability_tree)
        _write_json(
            archive,
            "agent/scenarios.json",
            {"scenarios": [item.model_dump(mode="json") for item in proposal.scenarios]},
        )
        _write_json(
            archive,
            "agent/entrypoints.json",
            {"entrypoints": [item.model_dump(mode="json") for item in proposal.entrypoints]},
        )
        for draft in sorted(proposal.workflow_drafts, key=lambda item: item.id):
            _write_json(archive, f"workflows/{draft.id}/graph.json", draft.graph)
            for entrypoint_id, execution_plan in sorted(execution_plans[draft.id].items()):
                _write_json(
                    archive,
                    f"workflows/{draft.id}/execution-plans/{entrypoint_id}.json",
                    execution_plan,
                )
        _write_json(
            archive,
            "locks/dependencies.lock.json",
            {"locks": [item.model_dump(mode="json") for item in dependency_locks]},
        )
        _write_json(archive, "evaluation/report.json", evaluation_report)
        _write_json(archive, "release/metadata.json", metadata)
    content = buffer.getvalue()
    return AgentReleasePackage(
        content=content,
        manifest_sha256=manifest_sha256,
        package_sha256=hashlib.sha256(content).hexdigest(),
        execution_plans=execution_plans,
    )


def _validate_dependency_locks(
    revision: AgentDraftRevision,
    dependency_locks: list[DependencyLock],
) -> None:
    locked = {
        (item.kind, item.subject_id, item.version): item.content_sha256
        for item in dependency_locks
    }
    missing = [
        f"{reference.id}@{reference.version}"
        for draft in revision.proposal.workflow_drafts
        for reference in draft.capability_refs
        if ("capability", reference.id, reference.version) not in locked
        or (
            reference.content_sha256 is not None
            and locked[("capability", reference.id, reference.version)]
            != reference.content_sha256
        )
    ]
    if missing:
        raise ValueError("missing dependency locks: " + ", ".join(sorted(missing)))


def _write_json(archive: zipfile.ZipFile, name: str, value: object) -> None:
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    if hasattr(value, "model_dump"):
        payload = canonical_json(value)  # type: ignore[arg-type]
    elif isinstance(value, dict):
        payload = canonical_json(value)
    else:
        raise TypeError(f"unsupported Agent release value: {type(value).__name__}")
    archive.writestr(info, payload.encode("utf-8"))
