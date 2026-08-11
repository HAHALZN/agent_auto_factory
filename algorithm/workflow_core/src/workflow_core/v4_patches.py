from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from agent_contracts import (
    AddStageOperation,
    BusinessStageNodeV4,
    ConnectOperation,
    DisconnectOperation,
    GraphCandidateView,
    GraphNodeChangeMarker,
    GraphPatch,
    GraphPatchOperation,
    GraphPatchStatus,
    InitializeGraphOperation,
    RemoveStageOperation,
    SetEntrypointOperation,
    UpdateStageOperation,
    WorkflowDraftRevision,
    WorkflowGraphV4,
    content_sha256,
)


class GraphPatchConflict(RuntimeError):
    pass


class GraphPatchInvalid(ValueError):
    pass


def graph_patch_sha256(
    *, session_id: str, base_revision: int, operations: list[GraphPatchOperation]
) -> str:
    return content_sha256(
        {
            "session_id": session_id,
            "base_revision": base_revision,
            "operations": [item.model_dump(mode="json") for item in operations],
        }
    )


def build_graph_patch(
    *,
    session_id: str,
    base_revision: int,
    operations: list[GraphPatchOperation],
    message_id: str,
    supersedes_patch_id: str | None = None,
    patch_id: str | None = None,
) -> GraphPatch:
    now = datetime.now(UTC)
    return GraphPatch(
        id=patch_id or str(uuid4()),
        session_id=session_id,
        base_revision=base_revision,
        operations=operations,
        patch_sha256=graph_patch_sha256(
            session_id=session_id,
            base_revision=base_revision,
            operations=operations,
        ),
        supersedes_patch_id=supersedes_patch_id,
        created_by_message_id=message_id,
        created_at=now,
        updated_at=now,
    )


def merge_pending_patch(
    pending: GraphPatch,
    *,
    operations: list[GraphPatchOperation],
    message_id: str,
) -> tuple[GraphPatch, GraphPatch]:
    if pending.status not in {GraphPatchStatus.PROPOSED, GraphPatchStatus.VALIDATED}:
        raise GraphPatchConflict("only an active pending patch can be superseded")
    superseded = pending.model_copy(
        update={"status": GraphPatchStatus.SUPERSEDED, "updated_at": datetime.now(UTC)}
    )
    merged = build_graph_patch(
        session_id=pending.session_id,
        base_revision=pending.base_revision,
        operations=[*pending.operations, *operations],
        message_id=message_id,
        supersedes_patch_id=pending.id,
    )
    return superseded, merged


def apply_graph_patch(
    committed: WorkflowDraftRevision,
    patch: GraphPatch,
    *,
    require_hash: str | None = None,
) -> WorkflowGraphV4:
    if committed.session_id != patch.session_id:
        raise GraphPatchConflict("patch and revision belong to different sessions")
    if committed.revision != patch.base_revision:
        raise GraphPatchConflict("patch base revision is stale")
    expected_hash = graph_patch_sha256(
        session_id=patch.session_id,
        base_revision=patch.base_revision,
        operations=patch.operations,
    )
    if patch.patch_sha256 != expected_hash or (
        require_hash is not None and require_hash != expected_hash
    ):
        raise GraphPatchConflict("patch hash mismatch")

    graph = committed.graph
    for operation in patch.operations:
        if operation.op == "INITIALIZE_GRAPH":
            if graph is not None or committed.revision != 0:
                raise GraphPatchInvalid("INITIALIZE_GRAPH is valid only for empty Revision 0")
            graph = operation.graph.model_copy(update={"revision": 1})
            continue
        if graph is None:
            raise GraphPatchInvalid("the first patch operation must initialize the graph")
        if operation.op == "ADD_STAGE":
            if any(node.id == operation.stage.id for node in graph.nodes):
                raise GraphPatchInvalid(f"node {operation.stage.id} already exists")
            graph = graph.model_copy(update={"nodes": [*graph.nodes, operation.stage]})
        elif operation.op == "REMOVE_STAGE":
            node = next((item for item in graph.nodes if item.id == operation.stage_id), None)
            if node is None or node.kind != "BUSINESS_STAGE":
                raise GraphPatchInvalid(f"business stage {operation.stage_id} does not exist")
            graph = graph.model_copy(
                update={
                    "nodes": [item for item in graph.nodes if item.id != operation.stage_id],
                    "edges": [
                        edge
                        for edge in graph.edges
                        if edge.source != operation.stage_id and edge.target != operation.stage_id
                    ],
                }
            )
        elif operation.op == "UPDATE_STAGE":
            if operation.stage.id != operation.stage_id:
                raise GraphPatchInvalid("updated stage id cannot change")
            replaced = False
            nodes: list[Any] = []
            for node in graph.nodes:
                if node.id == operation.stage_id and node.kind == "BUSINESS_STAGE":
                    nodes.append(
                        BusinessStageNodeV4(
                            id=node.id,
                            stage=operation.stage,
                            metadata=node.metadata,
                        )
                    )
                    replaced = True
                else:
                    nodes.append(node)
            if not replaced:
                raise GraphPatchInvalid(f"business stage {operation.stage_id} does not exist")
            graph = graph.model_copy(update={"nodes": nodes})
        elif operation.op == "CONNECT":
            if any(edge.id == operation.edge.id for edge in graph.edges):
                raise GraphPatchInvalid(f"edge {operation.edge.id} already exists")
            graph = graph.model_copy(update={"edges": [*graph.edges, operation.edge]})
        elif operation.op == "DISCONNECT":
            edges = [edge for edge in graph.edges if edge.id != operation.edge_id]
            if len(edges) == len(graph.edges):
                raise GraphPatchInvalid(f"edge {operation.edge_id} does not exist")
            graph = graph.model_copy(update={"edges": edges})
        elif operation.op == "SET_CONDITIONAL_ROUTE":
            if operation.control.type != "CONDITION":
                raise GraphPatchInvalid("conditional route must use CONDITION control")
            found = False
            edges = []
            for edge in graph.edges:
                if edge.id == operation.edge_id:
                    edges.append(edge.model_copy(update={"control": operation.control}))
                    found = True
                else:
                    edges.append(edge)
            if not found:
                raise GraphPatchInvalid(f"edge {operation.edge_id} does not exist")
            graph = graph.model_copy(update={"edges": edges})
        elif operation.op == "SET_ENTRYPOINT":
            entrypoints = [
                item for item in graph.entrypoints if item.id != operation.entrypoint.id
            ]
            graph = graph.model_copy(
                update={"entrypoints": [*entrypoints, operation.entrypoint]}
            )
        elif operation.op == "SET_STAGE_POLICY_OVERRIDE":
            if not any(
                node.id == operation.override.stage_id and node.kind == "BUSINESS_STAGE"
                for node in graph.nodes
            ):
                raise GraphPatchInvalid(
                    f"business stage {operation.override.stage_id} does not exist"
                )
            metadata = dict(graph.metadata)
            overrides = dict(metadata.get("stage_policy_overrides") or {})
            overrides[operation.override.stage_id] = operation.override.model_dump(mode="json")
            metadata["stage_policy_overrides"] = overrides
            graph = graph.model_copy(update={"metadata": metadata})
        else:  # pragma: no cover - discriminated union makes this unreachable
            raise GraphPatchInvalid(f"unsupported patch operation: {operation.op}")

    if graph is None:
        raise GraphPatchInvalid("patch did not produce a graph")
    return WorkflowGraphV4.model_validate(
        {**graph.model_dump(mode="json"), "revision": committed.revision + 1}
    )


def candidate_view(
    committed: WorkflowDraftRevision,
    patch: GraphPatch,
) -> GraphCandidateView:
    candidate = apply_graph_patch(committed, patch)
    committed_nodes = {node.id: node for node in committed.graph.nodes} if committed.graph else {}
    candidate_nodes = {node.id: node for node in candidate.nodes}
    markers = [
        GraphNodeChangeMarker(node_id=node_id, change="ADDED")
        for node_id in sorted(candidate_nodes.keys() - committed_nodes.keys())
    ]
    markers.extend(
        GraphNodeChangeMarker(node_id=node_id, change="DELETED")
        for node_id in sorted(committed_nodes.keys() - candidate_nodes.keys())
    )
    markers.extend(
        GraphNodeChangeMarker(node_id=node_id, change="MODIFIED")
        for node_id in sorted(committed_nodes.keys() & candidate_nodes.keys())
        if committed_nodes[node_id] != candidate_nodes[node_id]
    )
    return GraphCandidateView(
        session_id=committed.session_id,
        committed_revision=committed.revision,
        committed_graph=committed.graph,
        candidate_graph=candidate,
        pending_patch=patch,
        node_changes=markers,
    )


def initial_revision(*, session_id: str, actor_id: str) -> WorkflowDraftRevision:
    return WorkflowDraftRevision(
        id=str(uuid4()),
        session_id=session_id,
        revision=0,
        created_by=actor_id,
        created_at=datetime.now(UTC),
    )


def applied_revision(
    committed: WorkflowDraftRevision,
    patch: GraphPatch,
    *,
    actor_id: str,
    expected_hash: str,
) -> tuple[WorkflowDraftRevision, GraphPatch]:
    if patch.status not in {GraphPatchStatus.PROPOSED, GraphPatchStatus.VALIDATED}:
        raise GraphPatchConflict("patch is not pending")
    graph = apply_graph_patch(committed, patch, require_hash=expected_hash)
    now = datetime.now(UTC)
    revision = WorkflowDraftRevision(
        id=str(uuid4()),
        session_id=committed.session_id,
        revision=committed.revision + 1,
        graph=graph,
        graph_sha256=content_sha256(graph),
        created_from_patch_id=patch.id,
        created_by=actor_id,
        created_at=now,
    )
    applied = patch.model_copy(update={"status": GraphPatchStatus.APPLIED, "updated_at": now})
    return revision, applied


def initialization_operation(graph: WorkflowGraphV4) -> GraphPatchOperation:
    return InitializeGraphOperation(graph=graph)


def reverse_patch_operations(
    current: WorkflowGraphV4, target: WorkflowGraphV4
) -> list[GraphPatchOperation]:
    current_controls = {
        node.id: node for node in current.nodes if node.kind != "BUSINESS_STAGE"
    }
    target_controls = {
        node.id: node for node in target.nodes if node.kind != "BUSINESS_STAGE"
    }
    if current_controls != target_controls:
        raise GraphPatchInvalid(
            "reverse Patch cannot restore changed control nodes with Stage-only operations"
        )
    current_stages = {
        node.id: node for node in current.nodes if node.kind == "BUSINESS_STAGE"
    }
    target_stages = {
        node.id: node for node in target.nodes if node.kind == "BUSINESS_STAGE"
    }
    current_edges = {edge.id: edge for edge in current.edges}
    target_edges = {edge.id: edge for edge in target.edges}
    operations: list[GraphPatchOperation] = []
    for edge_id in sorted(
        edge_id
        for edge_id, edge in current_edges.items()
        if edge_id not in target_edges or target_edges[edge_id] != edge
    ):
        operations.append(DisconnectOperation(edge_id=edge_id))
    for stage_id in sorted(current_stages.keys() - target_stages.keys()):
        operations.append(RemoveStageOperation(stage_id=stage_id))
    for stage_id in sorted(target_stages.keys() - current_stages.keys()):
        operations.append(AddStageOperation(stage=target_stages[stage_id]))
    for stage_id in sorted(current_stages.keys() & target_stages.keys()):
        if current_stages[stage_id].stage != target_stages[stage_id].stage:
            operations.append(
                UpdateStageOperation(
                    stage_id=stage_id,
                    stage=target_stages[stage_id].stage,
                )
            )
    for edge_id in sorted(
        edge_id
        for edge_id, edge in target_edges.items()
        if edge_id not in current_edges or current_edges[edge_id] != edge
    ):
        operations.append(ConnectOperation(edge=target_edges[edge_id]))
    current_entrypoints = {item.id: item for item in current.entrypoints}
    for entrypoint in target.entrypoints:
        if current_entrypoints.get(entrypoint.id) != entrypoint:
            operations.append(SetEntrypointOperation(entrypoint=entrypoint))
    if not operations:
        raise GraphPatchInvalid("target revision is already current")
    return operations
