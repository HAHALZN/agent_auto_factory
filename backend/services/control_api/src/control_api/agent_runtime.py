from __future__ import annotations

from datetime import UTC, datetime

from agent_contracts import (
    AgentVersion,
    CapabilityPackageLock,
    CapabilityPackageSpec,
    ExecuteWorkflowRunRequest,
    WorkflowNodeRef,
    WorkflowReleaseView,
    content_sha256,
)
from agent_contracts.base import JsonObject


def build_agent_execution_request(
    version: AgentVersion,
    *,
    source_release_id: str,
    workspace_id: str,
    entrypoint_id: str,
    input: JsonObject,
    packages: list[CapabilityPackageSpec],
    actor_permissions: list[str],
    source_package_sha256: str | None = None,
    source_object_key: str | None = None,
) -> ExecuteWorkflowRunRequest:
    entrypoint = next(
        (item for item in version.entrypoints if item.id == entrypoint_id),
        None,
    )
    if entrypoint is None:
        raise KeyError(f"unknown Agent entrypoint: {entrypoint_id}")
    graph_id = version.workflow_bindings.get(entrypoint.workflow_draft_id)
    if graph_id is None:
        raise ValueError(f"AgentVersion has no graph binding for {entrypoint.workflow_draft_id}")
    graph = next((item for item in version.workflow_graphs if item.id == graph_id), None)
    if graph is None:
        raise ValueError(f"AgentVersion graph is unavailable: {graph_id}")
    if not any(item.id == entrypoint.workflow_entrypoint_id for item in graph.entrypoints):
        raise ValueError(
            f"AgentVersion graph entrypoint is unavailable: {entrypoint.workflow_entrypoint_id}"
        )
    package_locks = [
        CapabilityPackageLock(
            id=lock.subject_id,
            version=lock.version,
            content_sha256=lock.content_sha256,
        )
        for lock in version.dependency_locks
        if lock.kind == "package"
    ]
    actual_packages = sorted((item.id, item.version, item.content_sha256) for item in packages)
    expected_packages = sorted(
        (item.id, item.version, item.content_sha256) for item in package_locks
    )
    if graph.schema_version == "workflow.graph.v2":
        if actual_packages != expected_packages:
            raise ValueError("resolved packages do not match AgentVersion dependency locks")
    elif not set(expected_packages).issubset(set(actual_packages)):
        raise ValueError("runtime Catalog Snapshot is missing AgentVersion dependency locks")
    capability_locks = [
        WorkflowNodeRef(
            id=node.ref.id,
            version=node.ref.version,
            content_sha256=node.ref.content_sha256,
        )
        for node in graph.nodes
        if node.ref is not None
    ]
    release = WorkflowReleaseView(
        id=source_release_id,
        draft_id=entrypoint.workflow_draft_id,
        session_id=version.approved_revision_id,
        workspace_id=workspace_id,
        graph_id=graph.id,
        version=version.version,
        graph_sha256=content_sha256(graph),
        package_sha256=source_package_sha256 or version.package_sha256,
        object_key=source_object_key or version.object_key,
        capability_lock=capability_locks,
        package_lock=package_locks,
        risk_decisions=version.risk_decisions,
        published_at=version.published_at or datetime(1970, 1, 1, tzinfo=UTC),
    )
    return ExecuteWorkflowRunRequest(
        workspace_id=workspace_id,
        release=release,
        graph=graph,
        packages=packages,
        actor_permissions=actor_permissions,
        input=input,
        entrypoint_id=entrypoint.workflow_entrypoint_id,
    )
