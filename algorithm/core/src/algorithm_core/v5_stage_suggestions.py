"""Evidence-backed Stage-boundary Patch suggestions that never self-confirm."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import NAMESPACE_URL, UUID, uuid5

from agent_contracts import (
    PatchOperationV5,
    ProcessMetricObservation,
    ResourceRefV5,
    StageDefinition,
    StageFlowSpec,
    StageNodeV5,
    WorkflowEdgeV5,
    WorkflowGraphV5,
    WorkflowPatch,
    content_sha256,
    resource_content_sha256,
)
from workflow_core import V5PatchValidator


@dataclass(frozen=True)
class StageBoundaryPolicy:
    minimum_sample_count: int = 20
    handoff_rate: float = 0.25
    p95_queue_duration_ms: float = 3_600_000
    checkpoint_reuse_rate: float = 0.2


@dataclass(frozen=True)
class StageBoundarySuggestion:
    id: UUID
    workflow_id: str
    base_revision: int
    base_content_sha256: str
    stage_id: str
    action_ids: tuple[str, ...]
    reason_codes: tuple[str, ...]
    metric_refs: tuple[ResourceRefV5, ...]
    operations: tuple[PatchOperationV5, ...]
    validation_report_sha256: str
    status: Literal["PROPOSED"]
    content_sha256: str


DEFAULT_STAGE_BOUNDARY_POLICY = StageBoundaryPolicy()


def suggest_stage_boundaries(
    graph: WorkflowGraphV5,
    metrics: list[ProcessMetricObservation],
    policy: StageBoundaryPolicy = DEFAULT_STAGE_BOUNDARY_POLICY,
) -> list[StageBoundarySuggestion]:
    """Return only semantically valid Patch proposals backed by aggregate metrics."""
    graph_hash = resource_content_sha256(graph)
    suggestions: list[StageBoundarySuggestion] = []
    for node_index, node in enumerate(graph.nodes):
        if node.kind != "STAGE" or len(node.stage.flow.actions) < 2:
            continue
        by_action = _metrics_by_action(metrics, node.id)
        for boundary_index, action in enumerate(node.stage.flow.actions[:-1]):
            evidence = by_action.get(action.id, [])
            reason_codes = _reason_codes(evidence, policy)
            if not reason_codes:
                continue
            operations = _split_operations(
                graph, node_index, boundary_index, node.stage
            )
            if not operations:
                continue
            patch_id = uuid5(
                NAMESPACE_URL,
                (
                    f"v5:stage-boundary:{graph.id}:{graph.revision}:"
                    f"{node.id}:{action.id}:{','.join(reason_codes)}"
                ),
            )
            created_at = max(item.window_end for item in evidence)
            draft_patch = WorkflowPatch(
                id=str(patch_id),
                workflow_id=graph.id,
                base_revision=graph.revision,
                base_content_sha256=graph_hash,
                operations=list(operations),
                content_sha256="0" * 64,
                source_message_ids=[f"process-metrics:{item.id}" for item in evidence],
                created_by="stage-boundary-discovery",
                created_at=created_at,
            )
            patch = draft_patch.model_copy(
                update={"content_sha256": resource_content_sha256(draft_patch)}
            )
            report = V5PatchValidator().validate_workflow_patch(graph, patch)
            if not report.valid:
                continue
            metric_refs = tuple(
                ResourceRefV5(
                    id=f"process-metric:{item.id}",
                    version=item.window_version,
                    content_sha256=item.content_sha256,
                )
                for item in sorted(evidence, key=lambda value: str(value.id))
            )
            payload = {
                "id": str(patch_id),
                "workflow_id": graph.id,
                "base_revision": graph.revision,
                "base_content_sha256": graph_hash,
                "stage_id": node.id,
                "action_ids": [action.id],
                "reason_codes": reason_codes,
                "metric_refs": [item.model_dump(mode="json") for item in metric_refs],
                "operations": [item.model_dump(mode="json") for item in operations],
                "validation_report_sha256": report.content_hash,
                "status": "PROPOSED",
            }
            suggestions.append(
                StageBoundarySuggestion(
                    id=patch_id,
                    workflow_id=graph.id,
                    base_revision=graph.revision,
                    base_content_sha256=graph_hash,
                    stage_id=node.id,
                    action_ids=(action.id,),
                    reason_codes=tuple(reason_codes),
                    metric_refs=metric_refs,
                    operations=operations,
                    validation_report_sha256=report.content_hash,
                    status="PROPOSED",
                    content_sha256=content_sha256(payload),
                )
            )
    return sorted(suggestions, key=lambda item: (item.stage_id, item.action_ids))


def suggestion_patch(
    suggestion: StageBoundarySuggestion, *, actor_id: str, created_at: datetime
) -> WorkflowPatch:
    """Materialize a normal P2 Patch; confirmation remains a separate user action."""
    draft = WorkflowPatch(
        id=str(suggestion.id),
        workflow_id=suggestion.workflow_id,
        base_revision=suggestion.base_revision,
        base_content_sha256=suggestion.base_content_sha256,
        operations=list(suggestion.operations),
        content_sha256="0" * 64,
        source_message_ids=[f"stage-boundary-suggestion:{suggestion.id}"],
        created_by=actor_id,
        created_at=created_at,
    )
    return draft.model_copy(update={"content_sha256": resource_content_sha256(draft)})


def _metrics_by_action(
    metrics: list[ProcessMetricObservation], stage_id: str
) -> dict[str, list[ProcessMetricObservation]]:
    grouped: dict[str, list[ProcessMetricObservation]] = {}
    for item in metrics:
        if item.stage_id != stage_id or item.action_contract_ref is None:
            continue
        grouped.setdefault(item.action_contract_ref.id, []).append(item)
    return grouped


def _reason_codes(
    metrics: list[ProcessMetricObservation], policy: StageBoundaryPolicy
) -> list[str]:
    values = {
        item.metric_name: item.metric_value
        for item in metrics
        if item.sample_count >= policy.minimum_sample_count
    }
    reasons: list[str] = []
    if (values.get("handoff_rate") or 0) >= policy.handoff_rate:
        reasons.append("CROSS_TEAM_HANDOFF")
    if (values.get("p95_queue_duration_ms") or 0) >= policy.p95_queue_duration_ms:
        reasons.append("LONG_WAIT_BOUNDARY")
    if (values.get("checkpoint_reuse_rate") or 0) >= policy.checkpoint_reuse_rate:
        reasons.append("CHECKPOINT_REUSE")
    return reasons


def _split_operations(
    graph: WorkflowGraphV5,
    node_index: int,
    boundary_index: int,
    stage: StageDefinition,
) -> tuple[PatchOperationV5, ...]:
    first_actions = stage.flow.actions[: boundary_index + 1]
    second_actions = stage.flow.actions[boundary_index + 1 :]
    first_ids = {item.id for item in first_actions}
    second_ids = {item.id for item in second_actions}
    cross_edges = [
        edge
        for edge in stage.flow.edges
        if edge.source_action_id in first_ids and edge.target_action_id in second_ids
    ]
    if not cross_edges:
        return ()
    first_completion = sorted({edge.source_action_id for edge in cross_edges})
    second_entry = sorted({edge.target_action_id for edge in cross_edges})
    first_output = _combined_output_schema(first_actions, first_completion)
    continuation_id = _unique_continuation_id(graph, stage.id)
    first_stage = stage.model_copy(
        update={
            "output_schema": first_output,
            "acceptance": [
                criterion
                for item in first_actions
                if item.id in first_completion
                for criterion in item.contract.acceptance
            ],
            "flow": StageFlowSpec(
                actions=first_actions,
                edges=[
                    edge
                    for edge in stage.flow.edges
                    if edge.source_action_id in first_ids
                    and edge.target_action_id in first_ids
                ],
                entry_action_ids=[
                    item for item in stage.flow.entry_action_ids if item in first_ids
                ],
                completion_action_ids=first_completion,
            ),
            "handoff": {
                **stage.handoff,
                "discovered_boundary": True,
                "target_stage_id": continuation_id,
            },
        }
    )
    second_stage = stage.model_copy(
        update={
            "id": continuation_id,
            "name": f"{stage.name} — continuation",
            "input_schema": first_output,
            "flow": StageFlowSpec(
                actions=second_actions,
                edges=[
                    edge
                    for edge in stage.flow.edges
                    if edge.source_action_id in second_ids
                    and edge.target_action_id in second_ids
                ],
                entry_action_ids=second_entry,
                completion_action_ids=[
                    item for item in stage.flow.completion_action_ids if item in second_ids
                ],
            ),
            "handoff": {
                **stage.handoff,
                "discovered_boundary": True,
                "source_stage_id": stage.id,
            },
        }
    )
    operations: list[PatchOperationV5] = [
        PatchOperationV5(
            op="replace",
            path=f"/nodes/{node_index}/stage",
            value=first_stage.model_dump(mode="json"),
        ),
        PatchOperationV5(
            op="add",
            path="/nodes/-",
            value=StageNodeV5(
                id=continuation_id, stage=second_stage
            ).model_dump(mode="json"),
        ),
    ]
    for edge_index, edge in enumerate(graph.edges):
        if edge.source == stage.id:
            operations.append(
                PatchOperationV5(
                    op="replace",
                    path=f"/edges/{edge_index}/source",
                    value=continuation_id,
                )
            )
    operations.append(
        PatchOperationV5(
            op="add",
            path="/edges/-",
            value=WorkflowEdgeV5(
                id=_unique_edge_id(graph, f"{stage.id}_{continuation_id}"),
                source=stage.id,
                target=continuation_id,
            ).model_dump(mode="json"),
        )
    )
    return tuple(operations)


def _combined_output_schema(actions, completion_ids: list[str]):  # type: ignore[no-untyped-def]
    properties: dict[str, object] = {}
    required: list[str] = []
    for item in actions:
        if item.id not in completion_ids:
            continue
        schema = item.contract.standard_output_schema
        properties.update(schema.get("properties", {}))
        required.extend(str(value) for value in schema.get("required", []))
    return {
        "type": "object",
        "properties": properties,
        "required": sorted(set(required)),
    }


def _unique_continuation_id(graph: WorkflowGraphV5, stage_id: str) -> str:
    known = {node.id for node in graph.nodes}
    base = f"{stage_id}_continuation"
    candidate = base
    suffix = 2
    while candidate in known:
        candidate = f"{base}_{suffix}"
        suffix += 1
    return candidate


def _unique_edge_id(graph: WorkflowGraphV5, base: str) -> str:
    known = {edge.id for edge in graph.edges}
    candidate = base
    suffix = 2
    while candidate in known:
        candidate = f"{base}_{suffix}"
        suffix += 1
    return candidate
