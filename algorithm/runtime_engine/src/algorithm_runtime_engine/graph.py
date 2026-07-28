from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, TypedDict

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


def _merge_state(current: JsonObject, update: JsonObject) -> JsonObject:
    """Merge node deltas, preserving warnings emitted by parallel branches."""
    merged = dict(current)
    for key, value in update.items():
        if key in {"warnings", "paper_warnings"} and isinstance(value, list):
            existing = merged.get(key)
            combined = [*(existing if isinstance(existing, list) else []), *value]
            merged[key] = sorted({str(item) for item in combined})
        else:
            merged[key] = value
    return merged


class _RuntimeGraphState(TypedDict):
    value: Annotated[JsonObject, _merge_state]


class _CompiledRuntimeGraph:
    def __init__(self, graph: Any) -> None:
        self._graph = graph

    async def ainvoke(self, value: JsonObject, *args: Any, **kwargs: Any) -> JsonObject:
        result = await self._graph.ainvoke({"value": value}, *args, **kwargs)
        return _unwrap_result(result)

    def invoke(self, value: JsonObject, *args: Any, **kwargs: Any) -> JsonObject:
        result = self._graph.invoke({"value": value}, *args, **kwargs)
        return _unwrap_result(result)

    def get_graph(self, *args: Any, **kwargs: Any) -> Any:
        return self._graph.get_graph(*args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._graph, name)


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
        graph: Any = StateGraph(_RuntimeGraphState)
        for node_id in sorted(reachable):
            node = node_map[node_id]

            async def execute(
                wrapped: _RuntimeGraphState,
                *,
                selected_node: ManifestNode = node,
            ) -> _RuntimeGraphState:
                state = wrapped["value"]
                output = await invoker(selected_node, state)
                delta = {
                    key: value
                    for key, value in output.items()
                    if key != "_resource_bindings" and state.get(key) != value
                }
                return {"value": delta}

            graph.add_node(node_id, execute)
        for start_node in entry.start_nodes:
            graph.add_edge(START, start_node)
        outgoing: dict[str, list[ManifestEdge]] = defaultdict(list)
        for edge in manifest.edges:
            if edge.source in reachable and edge.target in reachable:
                outgoing[edge.source].append(edge)
        unconditional_incoming: dict[str, list[str]] = defaultdict(list)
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
                graph.add_conditional_edges(
                    node_id,
                    _conditional_router(conditional),
                    {
                        **{edge.target: edge.target for edge in conditional},
                        "__end__": END,
                    },
                )
            else:
                for edge in edges:
                    unconditional_incoming[edge.target].append(node_id)
        for target, sources in sorted(unconditional_incoming.items()):
            ordered_sources = sorted(set(sources))
            graph.add_edge(
                ordered_sources if len(ordered_sources) > 1 else ordered_sources[0],
                target,
            )
        return _CompiledRuntimeGraph(graph.compile(checkpointer=checkpointer))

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
) -> Callable[[_RuntimeGraphState], str]:
    ordered = sorted(
        edges,
        key=lambda edge: (
            edge.condition is not None and edge.condition.operator is ConditionOperator.ALWAYS
        ),
    )

    def route(wrapped: _RuntimeGraphState) -> str:
        state = wrapped["value"]
        for edge in ordered:
            if edge.condition is not None and evaluate_condition(edge.condition, state):
                return edge.target
        return "__end__"

    return route


def _unwrap_result(result: Any) -> JsonObject:
    output = result.get("value") if isinstance(result, dict) else None
    if not isinstance(output, dict):
        raise TypeError("compiled runtime graph returned an invalid state")
    return output
