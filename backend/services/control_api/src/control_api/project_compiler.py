from __future__ import annotations

import hashlib
import io
import zipfile
from dataclasses import dataclass

from agent_contracts import (
    AgentVersion,
    ProjectSolutionRevision,
    WorkflowGraph,
    canonical_json,
    content_sha256,
)
from workflow_core import GraphValidator


@dataclass(frozen=True)
class ProjectReleasePackage:
    content: bytes
    package_sha256: str
    base_agent_version_id: str
    base_agent_version_hash: str
    project_diff: dict[str, object]
    effective_workflow_graphs: dict[str, WorkflowGraph]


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
    effective_graphs = {graph.id: graph for graph in base.workflow_graphs}
    for override in proposal.workflow_overrides:
        if graph_hashes.get(override.workflow_id) != override.base_graph_sha256:
            raise ValueError(f"WorkflowOverride is stale: {override.workflow_id}")
        effective_graphs[override.workflow_id] = _apply_workflow_override(
            effective_graphs[override.workflow_id],
            override.operations,
        )
    validator = GraphValidator()
    for graph in effective_graphs.values():
        available = frozenset(
            f"input.{field}"
            for entrypoint in graph.entrypoints
            for field in (entrypoint.input_schema.get("required") or [])
        )
        validator.validate(
            graph,
            available_fact_keys=available,
            raise_on_error=True,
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
        "effective_workflow_graphs": {
            graph_id: graph.model_dump(mode="json")
            for graph_id, graph in sorted(effective_graphs.items())
        },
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
        for graph_id, graph in sorted(effective_graphs.items()):
            _write_json(archive, f"project/workflows/{graph_id}/graph.json", graph)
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
        effective_workflow_graphs=effective_graphs,
    )


def _apply_workflow_override(
    graph: WorkflowGraph,
    operations: list[dict[str, object]],
) -> WorkflowGraph:
    nodes = {node.id: node for node in graph.nodes}
    for operation in operations:
        if operation.get("op") != "merge_config":
            raise ValueError(f"unsupported WorkflowOverride operation: {operation.get('op')}")
        node_id = operation.get("node_id")
        value = operation.get("value")
        if not isinstance(node_id, str) or node_id not in nodes:
            raise ValueError(f"WorkflowOverride references unknown node: {node_id}")
        if not isinstance(value, dict):
            raise ValueError("WorkflowOverride merge_config value must be an object")
        node = nodes[node_id]
        nodes[node_id] = node.model_copy(update={"config": {**node.config, **value}})
    return graph.model_copy(
        update={"nodes": [nodes[node.id] for node in graph.nodes]},
        deep=True,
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
