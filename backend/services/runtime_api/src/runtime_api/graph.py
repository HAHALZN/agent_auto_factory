from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Awaitable, Callable
from typing import Any

from agent_contracts.base import JsonObject
from agent_contracts.solutions import (
    ConditionExpression,
    ConditionOperator,
    ManifestEdge,
    ManifestNode,
    SolutionManifest,
)
from langgraph.graph import END, START, StateGraph

NodeInvoker = Callable[[ManifestNode, JsonObject], Awaitable[JsonObject]]


class RuntimeGraphCompiler:
    def compile(
        self,
        *,
        manifest: SolutionManifest,
        entrypoint: str,
        invoker: NodeInvoker,
        checkpointer: Any = None,
    ) -> Any:
        entry = next(
            (candidate for candidate in manifest.entrypoints if candidate.name == entrypoint),
            None,
        )
        if entry is None:
            raise KeyError(f"unknown solution entrypoint: {entrypoint}")
        node_map = {node.id: node for node in manifest.nodes}
        reachable = _reachable_nodes(entry.start_nodes, manifest.edges)
        # Runtime state is a JSON object whose keys are declared by each immutable
        # solution manifest, so it cannot be represented as one static TypedDict.
        graph: Any = StateGraph(dict)

        for node_id in sorted(reachable):
            node = node_map[node_id]

            async def execute(
                state: JsonObject,
                *,
                selected_node: ManifestNode = node,
            ) -> JsonObject:
                return await invoker(selected_node, state)

            graph.add_node(node_id, execute)

        for start_node in entry.start_nodes:
            graph.add_edge(START, start_node)

        outgoing: dict[str, list[ManifestEdge]] = defaultdict(list)
        for edge in manifest.edges:
            if edge.source in reachable and edge.target in reachable:
                outgoing[edge.source].append(edge)

        for node_id in sorted(reachable):
            edges = outgoing.get(node_id, [])
            if not edges:
                graph.add_edge(node_id, END)
                continue
            conditional = [edge for edge in edges if edge.condition is not None]
            if conditional:
                if len(conditional) != len(edges):
                    raise ValueError(
                        f"node {node_id} cannot mix conditional and unconditional outgoing edges"
                    )
                route = _conditional_router(conditional)
                path_map = {edge.target: edge.target for edge in conditional}
                path_map["__end__"] = END
                graph.add_conditional_edges(node_id, route, path_map)
            else:
                for edge in edges:
                    graph.add_edge(node_id, edge.target)
        return graph.compile(checkpointer=checkpointer)

    def review_dag(
        self,
        *,
        manifest: SolutionManifest,
        entrypoint: str,
    ) -> JsonObject:
        """Project the exact executable subgraph back into a review-safe DAG."""
        entry = next(
            (candidate for candidate in manifest.entrypoints if candidate.name == entrypoint),
            None,
        )
        if entry is None:
            raise KeyError(f"unknown solution entrypoint: {entrypoint}")
        reachable = _reachable_nodes(entry.start_nodes, manifest.edges)
        return {
            "entrypoint": entry.model_dump(mode="json"),
            "nodes": [
                node.model_dump(mode="json") for node in manifest.nodes if node.id in reachable
            ],
            "edges": [
                edge.model_dump(mode="json")
                for edge in manifest.edges
                if edge.source in reachable and edge.target in reachable
            ],
        }


def evaluate_condition(expression: ConditionExpression, state: JsonObject) -> bool:
    if expression.operator is ConditionOperator.EXISTS:
        present, _ = _read_path(state, expression.path or "")
        return present
    if expression.operator is ConditionOperator.EQ:
        present, value = _read_path(state, expression.path or "")
        return present and value == expression.value
    if expression.operator is ConditionOperator.IN:
        present, value = _read_path(state, expression.path or "")
        return present and isinstance(expression.value, list) and value in expression.value
    if expression.operator in {
        ConditionOperator.GT,
        ConditionOperator.GTE,
        ConditionOperator.LT,
        ConditionOperator.LTE,
    }:
        present, value = _read_path(state, expression.path or "")
        if not present:
            return False
        try:
            if expression.operator is ConditionOperator.GT:
                return bool(value > expression.value)
            if expression.operator is ConditionOperator.GTE:
                return bool(value >= expression.value)
            if expression.operator is ConditionOperator.LT:
                return bool(value < expression.value)
            return bool(value <= expression.value)
        except TypeError:
            return False
    if expression.operator is ConditionOperator.ALWAYS:
        return True
    if expression.operator is ConditionOperator.NOT:
        return not evaluate_condition(expression.operands[0], state)
    if expression.operator is ConditionOperator.AND:
        return all(evaluate_condition(operand, state) for operand in expression.operands)
    if expression.operator is ConditionOperator.OR:
        return any(evaluate_condition(operand, state) for operand in expression.operands)
    raise ValueError(f"unsupported condition operator: {expression.operator}")


def _read_path(state: JsonObject, path: str) -> tuple[bool, Any]:
    current: Any = state
    for part in path.removeprefix("$.").split("."):
        if not part:
            continue
        if not isinstance(current, dict) or part not in current:
            return False, None
        current = current[part]
    return True, current


def _reachable_nodes(start_nodes: list[str], edges: list[ManifestEdge]) -> set[str]:
    adjacency: dict[str, list[str]] = defaultdict(list)
    for edge in edges:
        adjacency[edge.source].append(edge.target)
    reachable: set[str] = set()
    queue = deque(start_nodes)
    while queue:
        node_id = queue.popleft()
        if node_id in reachable:
            continue
        reachable.add(node_id)
        queue.extend(adjacency[node_id])
    return reachable


def _conditional_router(
    edges: list[ManifestEdge],
) -> Callable[[JsonObject], str]:
    ordered = sorted(
        edges,
        key=lambda edge: (
            edge.condition is not None and edge.condition.operator is ConditionOperator.ALWAYS
        ),
    )

    def route(state: JsonObject) -> str:
        for edge in ordered:
            if edge.condition is not None and evaluate_condition(edge.condition, state):
                return edge.target
        return "__end__"

    return route
