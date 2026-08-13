"""Structural and semantic validation for V5 Workflow and StageFlow patches."""

from __future__ import annotations

from collections import deque

from agent_contracts import (
    PatchValidationIssue,
    PatchValidationReport,
    StageFlowPatch,
    WorkflowGraphV5,
    WorkflowPatch,
    content_sha256,
)
from agent_contracts.base import JsonObject
from pydantic import ValidationError

from workflow_core.v5_patches import (
    apply_stage_flow_operations,
    apply_workflow_operations,
    stage_for,
)


class V5PatchValidator:
    def validate_workflow_patch(
        self, base: WorkflowGraphV5, patch: WorkflowPatch
    ) -> PatchValidationReport:
        issues = _preconditions(base, patch)
        candidate: WorkflowGraphV5 | None = None
        if not issues:
            try:
                candidate = apply_workflow_operations(base, patch.operations)
            except (KeyError, IndexError, TypeError, ValueError, ValidationError) as exc:
                issues.append(_issue("PATCH_SCHEMA_INVALID", "/operations", str(exc)))
        if candidate is not None:
            issues.extend(_workflow_reachability(candidate))
            issues.extend(_workflow_routes(candidate))
            issues.extend(_workflow_cycles(candidate))
            issues.extend(_human_gate_semantics(candidate))
            issues.extend(_cross_stage_dataflow(candidate))
        return _report(issues)

    def validate_stage_flow_patch(
        self, base: WorkflowGraphV5, patch: StageFlowPatch
    ) -> PatchValidationReport:
        issues = _preconditions(base, patch)
        if stage_for(base, patch.stage_id) is None:
            issues.append(_issue("UNKNOWN_STAGE", f"/stages/{patch.stage_id}", "unknown Stage"))
        candidate: WorkflowGraphV5 | None = None
        if not issues:
            try:
                candidate = apply_stage_flow_operations(base, patch)
            except (KeyError, IndexError, TypeError, ValueError, ValidationError) as exc:
                issues.append(_issue("PATCH_SCHEMA_INVALID", "/operations", str(exc)))
        if candidate is not None:
            stage = stage_for(candidate, patch.stage_id)
            if stage is not None:
                issues.extend(_action_reachability(stage))
                issues.extend(_action_cycles(stage))
                issues.extend(_action_dataflow(stage))
                issues.extend(_acceptance_completeness(stage))
                issues.extend(_stage_boundary_completeness(stage))
        return _report(issues)


def validate_workflow_graph(graph: WorkflowGraphV5) -> PatchValidationReport:
    issues = [
        *_workflow_reachability(graph),
        *_workflow_routes(graph),
        *_workflow_cycles(graph),
        *_human_gate_semantics(graph),
        *_cross_stage_dataflow(graph),
    ]
    for node in graph.nodes:
        if node.kind == "STAGE":
            issues.extend(_action_reachability(node.stage))
            issues.extend(_action_cycles(node.stage))
            issues.extend(_action_dataflow(node.stage))
            issues.extend(_acceptance_completeness(node.stage))
            issues.extend(_stage_boundary_completeness(node.stage))
    return _report(issues)


def _preconditions(
    base: WorkflowGraphV5, patch: WorkflowPatch
) -> list[PatchValidationIssue]:
    issues: list[PatchValidationIssue] = []
    if patch.workflow_id != base.id:
        issues.append(_issue("WORKFLOW_ID_MISMATCH", "/workflow_id", "wrong Workflow"))
    if patch.base_revision != base.revision:
        issues.append(_issue("STALE_BASE_REVISION", "/base_revision", "stale revision"))
    from agent_contracts import resource_content_sha256

    if patch.content_sha256 != resource_content_sha256(patch):
        issues.append(_issue("CONTENT_HASH_MISMATCH", "/content_sha256", "wrong patch hash"))
    if patch.base_content_sha256 != resource_content_sha256(base):
        issues.append(_issue("CONTENT_HASH_MISMATCH", "/base_content_sha256", "wrong hash"))
    return issues


def _workflow_reachability(graph: WorkflowGraphV5) -> list[PatchValidationIssue]:
    outgoing: dict[str, set[str]] = {}
    for edge in graph.edges:
        outgoing.setdefault(edge.source, set()).add(edge.target)
    start = next(node.id for node in graph.nodes if node.kind == "START")
    reached = _reachable(start, outgoing)
    issues = [
        _issue("WORKFLOW_UNREACHABLE", f"/stages/{node.id}", "Stage is unreachable")
        for node in graph.nodes
        if node.kind == "STAGE" and node.id not in reached
    ]
    issues.extend(
        _issue("WORKFLOW_END_UNREACHABLE", f"/nodes/{node.id}", "End is unreachable")
        for node in graph.nodes
        if node.kind == "END" and node.id not in reached
    )
    return issues


def _workflow_routes(graph: WorkflowGraphV5) -> list[PatchValidationIssue]:
    issues: list[PatchValidationIssue] = []
    for node in graph.nodes:
        outgoing = [edge for edge in graph.edges if edge.source == node.id]
        if node.kind == "ROUTER":
            conditional = [edge for edge in outgoing if edge.control.type == "CONDITION"]
            routes = [edge.control.route for edge in conditional]
            if len(conditional) != len(outgoing) or len(routes) != len(set(routes)):
                issues.append(
                    _issue(
                        "WORKFLOW_ROUTES_INVALID",
                        f"/nodes/{node.id}",
                        "Router requires unique CONDITION routes",
                    )
                )
            if sum(edge.control.default for edge in conditional) != 1:
                issues.append(
                    _issue(
                        "WORKFLOW_ROUTE_DEFAULT_INVALID",
                        f"/nodes/{node.id}",
                        "Router requires exactly one default route",
                    )
                )
        elif node.kind == "HUMAN_GATE" and any(
            edge.control.type != "HUMAN_DECISION" for edge in outgoing
        ):
            issues.append(
                _issue(
                    "HUMAN_GATE_ROUTES_INVALID",
                    f"/nodes/{node.id}",
                    "Human Gate may only emit HUMAN_DECISION routes",
                )
            )
    return issues


def _workflow_cycles(graph: WorkflowGraphV5) -> list[PatchValidationIssue]:
    incoming = {node.id: 0 for node in graph.nodes}
    outgoing: dict[str, list[str]] = {}
    for edge in graph.edges:
        incoming[edge.target] += 1
        outgoing.setdefault(edge.source, []).append(edge.target)
    queue = deque(sorted(node_id for node_id, count in incoming.items() if count == 0))
    visited = 0
    while queue:
        current = queue.popleft()
        visited += 1
        for target in outgoing.get(current, []):
            incoming[target] -= 1
            if incoming[target] == 0:
                queue.append(target)
    if visited == len(incoming):
        return []
    return [_issue("WORKFLOW_CYCLE", "/edges", "Workflow contains a cycle")]


def _human_gate_semantics(graph: WorkflowGraphV5) -> list[PatchValidationIssue]:
    issues: list[PatchValidationIssue] = []
    for node in graph.nodes:
        if node.kind != "HUMAN_GATE":
            continue
        routes = {
            edge.control.route
            for edge in graph.edges
            if edge.source == node.id and edge.control.type == "HUMAN_DECISION"
        }
        if set(node.routes) != routes:
            issues.append(
                _issue(
                    "HUMAN_GATE_ROUTES_INCOMPLETE",
                    f"/nodes/{node.id}/routes",
                    "Gate routes must match HUMAN_DECISION edges",
                )
            )
        forbidden = {"action", "action_contract", "provider", "human_provider"}
        if forbidden.intersection(node.metadata):
            issues.append(
                _issue(
                    "HUMAN_GATE_HAS_ACTION_CONTRACT",
                    f"/nodes/{node.id}/metadata",
                    "Human Gate is a decision boundary, not Human work",
                )
            )
    return issues


def _cross_stage_dataflow(graph: WorkflowGraphV5) -> list[PatchValidationIssue]:
    issues: list[PatchValidationIssue] = []
    by_id = {node.id: node for node in graph.nodes}
    predecessors: dict[str, set[str]] = {node.id: set() for node in graph.nodes}
    successors: dict[str, set[str]] = {node.id: set() for node in graph.nodes}
    incoming = {node.id: 0 for node in graph.nodes}
    for edge in graph.edges:
        predecessors[edge.target].add(edge.source)
        successors[edge.source].add(edge.target)
        incoming[edge.target] += 1
    start_inputs: set[str] = set()
    for entrypoint in graph.entrypoints:
        start_inputs.update(_required(entrypoint.input_schema))
    available_after: dict[str, set[str]] = {}
    queue = deque(sorted(node_id for node_id, count in incoming.items() if count == 0))
    while queue:
        node_id = queue.popleft()
        node = by_id[node_id]
        available = set().union(
            *(available_after.get(source, set()) for source in predecessors[node_id])
        )
        if node.kind == "START":
            available.update(start_inputs)
            available.update(_required(node.output_schema))
        elif node.kind == "STAGE":
            required = _required(node.stage.input_schema)
            if not required.issubset(available):
                missing = sorted(required - available)
                issues.append(
                    _issue(
                        "STAGE_INPUT_UNSATISFIED",
                        f"/stages/{node.id}/input_schema",
                        f"missing inputs: {', '.join(missing)}",
                    )
                )
            available = _required(node.stage.output_schema)
        available_after[node_id] = available
        for target in sorted(successors[node_id]):
            incoming[target] -= 1
            if incoming[target] == 0:
                queue.append(target)
    return issues


def _stage_boundary_completeness(stage) -> list[PatchValidationIssue]:  # type: ignore[no-untyped-def]
    by_id = {action.id: action for action in stage.flow.actions}
    produced: set[str] = set()
    for action_id in stage.flow.completion_action_ids:
        produced.update(_required(by_id[action_id].contract.standard_output_schema))
    required = _required(stage.output_schema)
    if required.issubset(produced):
        return []
    missing = sorted(required - produced)
    return [
        _issue(
            "STAGE_OUTPUT_UNSATISFIED",
            f"/stages/{stage.id}/output_schema",
            f"missing outputs: {', '.join(missing)}",
        )
    ]


def _action_reachability(stage) -> list[PatchValidationIssue]:  # type: ignore[no-untyped-def]
    outgoing: dict[str, set[str]] = {}
    for edge in stage.flow.edges:
        outgoing.setdefault(edge.source_action_id, set()).add(edge.target_action_id)
    reached: set[str] = set()
    for entry in stage.flow.entry_action_ids:
        reached.update(_reachable(entry, outgoing))
    return [
        _issue(
            "ACTION_UNREACHABLE",
            f"/stages/{stage.id}/flow/actions/{action.id}",
            "Action is unreachable",
        )
        for action in stage.flow.actions
        if action.id not in reached
    ]


def _action_cycles(stage) -> list[PatchValidationIssue]:  # type: ignore[no-untyped-def]
    incoming = {action.id: 0 for action in stage.flow.actions}
    outgoing: dict[str, list[str]] = {}
    for edge in stage.flow.edges:
        incoming[edge.target_action_id] += 1
        outgoing.setdefault(edge.source_action_id, []).append(edge.target_action_id)
    queue = deque(sorted(key for key, count in incoming.items() if count == 0))
    visited = 0
    while queue:
        current = queue.popleft()
        visited += 1
        for target in outgoing.get(current, []):
            incoming[target] -= 1
            if incoming[target] == 0:
                queue.append(target)
    if visited == len(incoming):
        return []
    return [_issue("ACTION_CYCLE", f"/stages/{stage.id}/flow", "StageFlow contains a cycle")]


def _action_dataflow(stage) -> list[PatchValidationIssue]:  # type: ignore[no-untyped-def]
    remaining = {action.id: action for action in stage.flow.actions}
    predecessor_ids: dict[str, set[str]] = {action.id: set() for action in stage.flow.actions}
    for edge in stage.flow.edges:
        predecessor_ids[edge.target_action_id].add(edge.source_action_id)
    completed: set[str] = set()
    available_after: dict[str, set[str]] = {}
    issues: list[PatchValidationIssue] = []
    while remaining:
        ready = sorted(
            action_id
            for action_id in remaining
            if predecessor_ids[action_id].issubset(completed)
        )
        if not ready:
            break
        for action_id in ready:
            action = remaining.pop(action_id)
            available = _required(stage.input_schema)
            for predecessor_id in predecessor_ids[action_id]:
                available.update(available_after.get(predecessor_id, set()))
            required = _required(action.contract.input_schema)
            if not required.issubset(available):
                missing = sorted(required - available)
                issues.append(
                    _issue(
                        "ACTION_INPUT_UNSATISFIED",
                        f"/stages/{stage.id}/flow/actions/{action.id}/input_schema",
                        f"missing inputs: {', '.join(missing)}",
                    )
                )
            available_after[action_id] = _required(
                action.contract.standard_output_schema
            )
            completed.add(action_id)
    return issues


def _acceptance_completeness(stage) -> list[PatchValidationIssue]:  # type: ignore[no-untyped-def]
    return [
        _issue(
            "ACTION_ACCEPTANCE_EMPTY",
            f"/stages/{stage.id}/flow/actions/{action.id}/acceptance",
            "Action acceptance must not be empty",
        )
        for action in stage.flow.actions
        if not action.contract.acceptance
    ]


def _required(schema: JsonObject) -> set[str]:
    required = schema.get("required")
    if not isinstance(required, list):
        return set()
    return {str(item) for item in required}


def _reachable(start: str, outgoing: dict[str, set[str]]) -> set[str]:
    reached: set[str] = set()
    queue = deque([start])
    while queue:
        current = queue.popleft()
        if current in reached:
            continue
        reached.add(current)
        queue.extend(sorted(outgoing.get(current, set())))
    return reached


def _issue(code: str, path: str, message: str) -> PatchValidationIssue:
    return PatchValidationIssue(code=code, path=path, message=message, severity="ERROR")


def _report(issues: list[PatchValidationIssue]) -> PatchValidationReport:
    ordered = sorted(issues, key=lambda issue: (issue.path, issue.code))
    schema_valid = not any(issue.code == "PATCH_SCHEMA_INVALID" for issue in ordered)
    semantic_valid = schema_valid and not ordered
    return PatchValidationReport(
        schema_valid=schema_valid,
        semantic_valid=semantic_valid,
        issues=ordered,
        content_hash=content_sha256(
            {"issues": [issue.model_dump(mode="json") for issue in ordered]}
        ),
    )
