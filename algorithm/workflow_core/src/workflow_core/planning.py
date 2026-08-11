from __future__ import annotations

from collections import defaultdict

from agent_contracts import WorkflowGraph, WorkflowGraphV4
from agent_contracts.base import StrictModel
from pydantic import Field

from workflow_core.validation import GraphValidator


class ExecutionPlan(StrictModel):
    graph_id: str
    graph_revision: int
    entrypoint_id: str
    ordered_node_ids: list[str]
    outgoing_edge_ids: dict[str, list[str]] = Field(default_factory=dict)


class ExecutionPlanCompiler:
    """Compile Graph IR into a runtime-neutral, deterministic execution plan."""

    def __init__(self, validator: GraphValidator | None = None) -> None:
        self.validator = validator or GraphValidator()

    def compile(
        self,
        graph: WorkflowGraph | WorkflowGraphV4,
        *,
        entrypoint_id: str,
        available_fact_keys: frozenset[str] = frozenset(),
    ) -> ExecutionPlan:
        self.validator.validate(
            graph,
            available_fact_keys=available_fact_keys,
            raise_on_error=True,
        )
        entrypoint = next(
            (candidate for candidate in graph.entrypoints if candidate.id == entrypoint_id),
            None,
        )
        if entrypoint is None:
            raise KeyError(f"unknown workflow entrypoint: {entrypoint_id}")
        incoming = {node.id: 0 for node in graph.nodes}
        outgoing_nodes: dict[str, list[str]] = defaultdict(list)
        outgoing_edges: dict[str, list[str]] = defaultdict(list)
        for edge in graph.edges:
            incoming[edge.target] += 1
            outgoing_nodes[edge.source].append(edge.target)
            outgoing_edges[edge.source].append(edge.id)
        queue = sorted(node_id for node_id, degree in incoming.items() if degree == 0)
        ordered: list[str] = []
        while queue:
            node_id = queue.pop(0)
            ordered.append(node_id)
            for target in sorted(outgoing_nodes[node_id]):
                incoming[target] -= 1
                if incoming[target] == 0:
                    queue.append(target)
                    queue.sort()
        return ExecutionPlan(
            graph_id=graph.id,
            graph_revision=graph.revision,
            entrypoint_id=entrypoint.id,
            ordered_node_ids=ordered,
            outgoing_edge_ids={key: sorted(value) for key, value in outgoing_edges.items()},
        )
