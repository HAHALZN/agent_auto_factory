from __future__ import annotations

from collections import defaultdict, deque
from typing import Any

from agent_contracts import WorkflowGraph, WorkflowGraphV4
from agent_contracts.base import StrictModel
from pydantic import Field


class GraphValidationReport(StrictModel):
    valid: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    must_available: dict[str, list[str]] = Field(default_factory=dict)
    may_available: dict[str, list[str]] = Field(default_factory=dict)


class GraphValidationError(ValueError):
    def __init__(self, report: GraphValidationReport) -> None:
        self.report = report
        super().__init__("; ".join(report.errors))


class GraphValidator:
    """Validate V2 Graph IR without importing a concrete workflow runtime."""

    def validate(
        self,
        graph: WorkflowGraph | WorkflowGraphV4,
        *,
        available_fact_keys: frozenset[str] = frozenset(),
        raise_on_error: bool = False,
    ) -> GraphValidationReport:
        errors: list[str] = []
        node_by_id = {node.id: node for node in graph.nodes}
        incoming: dict[str, list[str]] = defaultdict(list)
        outgoing: dict[str, list[str]] = defaultdict(list)
        outgoing_edges: dict[str, list[Any]] = defaultdict(list)
        for edge in graph.edges:
            incoming[edge.target].append(edge.source)
            outgoing[edge.source].append(edge.target)
            outgoing_edges[edge.source].append(edge)

        starts = [node.id for node in graph.nodes if _kind(node) == "START"]
        ends = [node.id for node in graph.nodes if _kind(node) == "END"]
        if len(starts) != 1:
            errors.append("workflow requires exactly one start node")
        if not ends:
            errors.append("workflow requires at least one end node")
        for entrypoint in graph.entrypoints:
            start = node_by_id[entrypoint.start_node]
            if _kind(start) != "START":
                errors.append(f"entrypoint {entrypoint.id} must reference a start node")

        order = self._topological_order(graph, incoming, outgoing)
        if order is None:
            errors.append("workflow graph must be acyclic")
            order = []
        else:
            reachable = self._reachable(graph.entrypoints[0].start_node, outgoing)
            unreachable = sorted(set(node_by_id) - reachable)
            if unreachable:
                errors.append(f"unreachable nodes: {', '.join(unreachable)}")
            dead_ends = sorted(
                node.id
                for node in graph.nodes
                if not outgoing[node.id] and _kind(node) != "END"
            )
            if dead_ends:
                errors.append(f"non-end terminal nodes: {', '.join(dead_ends)}")

        for node in graph.nodes:
            edges = outgoing_edges[node.id]
            if _kind(node) == "ROUTER":
                conditional = [
                    edge for edge in edges if str(edge.control.type).upper() == "CONDITION"
                ]
                if len(conditional) < 2 or len(conditional) != len(edges):
                    errors.append(f"router {node.id} requires at least two conditional edges")
                if len([edge for edge in conditional if edge.control.default]) != 1:
                    errors.append(f"router {node.id} requires exactly one default route")
            elif any(str(edge.control.type).upper() == "CONDITION" for edge in edges):
                errors.append(f"non-router node {node.id} cannot emit condition edges")
            if _kind(node) == "JOIN" and len(set(incoming[node.id])) < 2:
                errors.append(f"AND join {node.id} requires at least two incoming branches")
            for name, binding in getattr(node, "bindings", {}).items():
                if (
                    binding.required
                    and binding.default is None
                    and binding.fact_key not in available_fact_keys
                ):
                    errors.append(
                        f"node {node.id} binding {name} requires unavailable fact "
                        f"{binding.fact_key}"
                    )

        must, may = self._validate_data_flow(
            graph,
            order,
            outgoing_edges,
            available_fact_keys,
            errors,
        )
        report = GraphValidationReport(
            valid=not errors,
            errors=errors,
            must_available={node_id: sorted(fields) for node_id, fields in must.items()},
            may_available={node_id: sorted(fields) for node_id, fields in may.items()},
        )
        if raise_on_error and not report.valid:
            raise GraphValidationError(report)
        return report

    @staticmethod
    def _topological_order(
        graph: WorkflowGraph | WorkflowGraphV4,
        incoming: dict[str, list[str]],
        outgoing: dict[str, list[str]],
    ) -> list[str] | None:
        indegree = {node.id: len(incoming[node.id]) for node in graph.nodes}
        queue = deque(sorted(node_id for node_id, degree in indegree.items() if degree == 0))
        order: list[str] = []
        while queue:
            node_id = queue.popleft()
            order.append(node_id)
            for target in sorted(outgoing[node_id]):
                indegree[target] -= 1
                if indegree[target] == 0:
                    queue.append(target)
        return order if len(order) == len(graph.nodes) else None

    @staticmethod
    def _reachable(start: str, outgoing: dict[str, list[str]]) -> set[str]:
        reachable: set[str] = set()
        queue = deque([start])
        while queue:
            node_id = queue.popleft()
            if node_id in reachable:
                continue
            reachable.add(node_id)
            queue.extend(outgoing[node_id])
        return reachable

    @staticmethod
    def _validate_data_flow(
        graph: WorkflowGraph | WorkflowGraphV4,
        order: list[str],
        outgoing_edges: dict[str, list[Any]],
        available_fact_keys: frozenset[str],
        errors: list[str],
    ) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
        node_by_id = {node.id: node for node in graph.nodes}
        must_after: dict[str, set[str]] = defaultdict(set)
        may_after: dict[str, set[str]] = defaultdict(set)
        incoming_must: dict[str, list[set[str]]] = defaultdict(list)
        incoming_may: dict[str, list[set[str]]] = defaultdict(list)
        entry_fields = {
            name
            for entrypoint in graph.entrypoints
            for name in (entrypoint.input_schema.get("required") or [])
        }

        for node_id in order:
            node = node_by_id[node_id]
            predecessor_must = incoming_must[node_id]
            predecessor_may = incoming_may[node_id]
            if _kind(node) == "START":
                must_before = set(entry_fields)
                may_before = set(entry_fields)
            elif _kind(node) == "JOIN":
                must_before = set().union(*predecessor_must) if predecessor_must else set()
                may_before = set().union(*predecessor_may) if predecessor_may else set()
            else:
                must_before = (
                    set.intersection(*map(set, predecessor_must)) if predecessor_must else set()
                )
                may_before = set().union(*predecessor_may) if predecessor_may else set()

            bound_inputs = {
                name
                for name, binding in getattr(node, "bindings", {}).items()
                if binding.default is not None or binding.fact_key in available_fact_keys
            }
            input_schema, output_schema = _node_schemas(node)
            required_inputs = set(input_schema.get("required") or [])
            missing = sorted(required_inputs - must_before - bound_inputs)
            if missing:
                errors.append(f"node {node.id} may miss required inputs: {', '.join(missing)}")

            output_properties = set((output_schema.get("properties") or {}).keys())
            required_outputs = set(output_schema.get("required") or [])
            must_after[node_id] = must_before | required_outputs
            may_after[node_id] = may_before | output_properties

            for edge in outgoing_edges[node_id]:
                target_must = set(must_after[node_id])
                target_may = set(may_after[node_id])
                for mapping in getattr(edge, "data_mapping", []):
                    source_name = mapping.source_path.removeprefix("$.").split(".", 1)[0]
                    target_name = mapping.target_path.removeprefix("$.").split(".", 1)[0]
                    if source_name in must_after[node_id]:
                        target_must.add(target_name)
                    if source_name in may_after[node_id]:
                        target_may.add(target_name)
                incoming_must[edge.target].append(target_must)
                incoming_may[edge.target].append(target_may)
        return must_after, may_after


def _kind(node: Any) -> str:
    return str(node.kind).upper()


def _node_schemas(node: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    stage = getattr(node, "stage", None)
    if stage is not None:
        return stage.input_schema, stage.output_schema
    return (
        getattr(node, "input_schema", {}) or {},
        getattr(node, "output_schema", {}) or {},
    )
