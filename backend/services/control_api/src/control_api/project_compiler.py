from __future__ import annotations

import hashlib
import io
import zipfile
from dataclasses import dataclass

from agent_contracts import (
    AgentVersion,
    ProjectSolutionRevision,
    canonical_json,
    content_sha256,
)


@dataclass(frozen=True)
class ProjectReleasePackage:
    content: bytes
    package_sha256: str
    base_agent_version_id: str
    base_agent_version_hash: str
    project_diff: dict[str, object]


def build_project_release_package(
    base: AgentVersion,
    revision: ProjectSolutionRevision,
    *,
    compiler_version: str,
) -> ProjectReleasePackage:
    if revision.status != "confirmed":
        raise ValueError("ProjectSolutionRevision is not confirmed")
    if revision.content_hash != content_sha256(revision.proposal):
        raise ValueError("ProjectSolutionRevision content hash is stale")
    proposal = revision.proposal
    if (
        proposal.base_agent_version_id != base.id
        or proposal.base_agent_version_hash != base.manifest_sha256
    ):
        raise ValueError("base AgentVersion id or hash does not match the confirmed solution")
    if proposal.pending_decisions:
        raise ValueError("ProjectSolution has pending decisions")
    locked_capabilities = {
        lock.subject_id for lock in base.dependency_locks if lock.kind == "capability"
    }
    disabled_capabilities = {
        binding.capability_id
        for binding in proposal.capability_bindings
        if not binding.enabled or binding.binding_type == "disabled"
    }
    unsafe_disabled = sorted(locked_capabilities.intersection(disabled_capabilities))
    if unsafe_disabled:
        raise ValueError(
            "disabled capability remains in base graph dependency lock: "
            + ", ".join(unsafe_disabled)
        )
    configured = sorted(
        binding.capability_id
        for binding in proposal.capability_bindings
        if binding.configuration
    )
    if configured:
        raise ValueError(
            "unsupported project capability configuration: " + ", ".join(configured)
        )
    graph_hashes = {graph.id: content_sha256(graph) for graph in base.workflow_graphs}
    for override in proposal.workflow_overrides:
        if graph_hashes.get(override.workflow_id) != override.base_graph_sha256:
            raise ValueError(f"WorkflowOverride is stale: {override.workflow_id}")
        if override.operations:
            raise ValueError(
                f"unsupported WorkflowOverride operations: {override.workflow_id}"
            )
    project_diff: dict[str, object] = {
        "capability_bindings": [
            item.model_dump(mode="json") for item in proposal.capability_bindings
        ],
        "workflow_overrides": [
            item.model_dump(mode="json") for item in proposal.workflow_overrides
        ],
        "included_scope": proposal.included_scope,
        "excluded_scope": proposal.excluded_scope,
        "constraints": proposal.constraints,
    }
    manifest = {
        "schema_version": "project.release.v2",
        "project_id": proposal.project_id,
        "solution_revision_id": revision.id,
        "solution_content_hash": revision.content_hash,
        "base_agent_version_id": base.id,
        "base_agent_version_hash": base.manifest_sha256,
        "base_agent_package_hash": base.package_sha256,
        "project_diff_hash": content_sha256(project_diff),
        "compiler_version": compiler_version,
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        _write_json(archive, "project/manifest.json", manifest)
        _write_json(
            archive,
            "base/agent-version.lock.json",
            {
                "id": base.id,
                "manifest_sha256": base.manifest_sha256,
                "package_sha256": base.package_sha256,
                "object_key": base.object_key,
            },
        )
        _write_json(archive, "project/diff.json", project_diff)
        _write_json(archive, "project/requirements.json", proposal.requirements)
        _write_json(
            archive,
            "release/metadata.json",
            {"compiler_version": compiler_version, "manifest_sha256": content_sha256(manifest)},
        )
    content = buffer.getvalue()
    return ProjectReleasePackage(
        content=content,
        package_sha256=hashlib.sha256(content).hexdigest(),
        base_agent_version_id=base.id,
        base_agent_version_hash=base.manifest_sha256,
        project_diff=project_diff,
    )


def _write_json(archive: zipfile.ZipFile, name: str, value: object) -> None:
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    if hasattr(value, "model_dump"):
        payload = canonical_json(value)  # type: ignore[arg-type]
    elif isinstance(value, dict):
        payload = canonical_json(value)
    else:
        raise TypeError(f"unsupported Project release value: {type(value).__name__}")
    archive.writestr(info, payload.encode("utf-8"))
