from __future__ import annotations

from collections import defaultdict
from collections.abc import Awaitable, Callable
from operator import add
from typing import Annotated, Any, TypedDict

from agent_contracts import WorkflowEdge, WorkflowGraph, WorkflowNode, WorkflowNodeKind
from agent_contracts.base import JsonObject
from langgraph.graph import END, START, StateGraph
from workflow_core import ExecutionPlanCompiler

WorkflowNodeInvoker = Callable[[WorkflowNode, JsonObject], Awaitable[JsonObject]]
WorkflowEdgeObserver = Callable[[WorkflowEdge, JsonObject], Awaitable[None]]


def _merge_state(current: JsonObject, update: JsonObject) -> JsonObject:
    return {**current, **update}


class _WorkflowState(TypedDict):
    value: Annotated[JsonObject, _merge_state]
    executed: Annotated[list[str], add]


class _CompiledWorkflow:
    def __init__(self, graph: Any) -> None:
        self._graph = graph

    async def ainvoke(self, value: JsonObject, *args: Any, **kwargs: Any) -> JsonObject:
        result = await self._graph.ainvoke(
            {"value": value, "executed": []},
            *args,
            **kwargs,
        )
        output = result.get("value") if isinstance(result, dict) else None
        if not isinstance(output, dict):
            raise TypeError("compiled workflow returned an invalid state")
        return output

    def get_graph(self, *args: Any, **kwargs: Any) -> Any:
        return self._graph.get_graph(*args, **kwargs)


class LangGraphWorkflowCompiler:
    """Runtime-owned adapter from the shared V2 Graph IR to LangGraph."""

    def __init__(self) -> None:
        self.plan_compiler = ExecutionPlanCompiler()

    def compile(
        self,
        *,
        workflow: WorkflowGraph,
        entrypoint: str,
        invoker: WorkflowNodeInvoker,
        edge_observer: WorkflowEdgeObserver | None = None,
        available_fact_keys: frozenset[str] = frozenset(),
        checkpointer: Any = None,
    ) -> Any:
        plan = self.plan_compiler.compile(
            workflow,
            entrypoint_id=entrypoint,
            available_fact_keys=available_fact_keys,
        )
        node_by_id = {node.id: node for node in workflow.nodes}
        edge_by_id = {edge.id: edge for edge in workflow.edges}
        incoming_edges: dict[str, list[WorkflowEdge]] = defaultdict(list)
        for edge in workflow.edges:
            incoming_edges[edge.target].append(edge)
        outgoing_edges: dict[str, list[WorkflowEdge]] = defaultdict(list)
        for edge in workflow.edges:
            outgoing_edges[edge.source].append(edge)
        graph: Any = StateGraph(_WorkflowState)

        executable_ids = [
            node_id
            for node_id in plan.ordered_node_ids
            if node_by_id[node_id].kind not in {WorkflowNodeKind.START, WorkflowNodeKind.END}
        ]
        for node_id in executable_ids:
            node = node_by_id[node_id]

            async def execute(
                wrapped: _WorkflowState,
                *,
                selected_node: WorkflowNode = node,
            ) -> _WorkflowState:
                current = wrapped["value"]
                prepared = _prepare_node_input(
                    selected_node,
                    current,
                    incoming_edges[selected_node.id],
                    executed=frozenset(wrapped["executed"]),
                    node_by_id=node_by_id,
                )
                output = await invoker(selected_node, prepared)
                changed = {
                    key: value
                    for key, value in output.items()
                    if current.get(key) != value
                }
                selected_outgoing = outgoing_edges[selected_node.id]
                if edge_observer is not None and not any(
                    edge.control.type == "condition" for edge in selected_outgoing
                ):
                    observed_state = {**current, **changed}
                    for observed_edge in selected_outgoing:
                        await edge_observer(observed_edge, observed_state)
                return {
                    "value": changed,
                    "executed": [selected_node.id],
                }

            graph.add_node(node_id, execute)

        incoming_unconditional: dict[str, list[str]] = defaultdict(list)
        for source_id in plan.ordered_node_ids:
            source = node_by_id[source_id]
            edges = [edge_by_id[item] for item in plan.outgoing_edge_ids.get(source_id, [])]
            if source.kind is WorkflowNodeKind.START:
                for edge in edges:
                    target = node_by_id[edge.target]
                    graph.add_edge(START, END if target.kind is WorkflowNodeKind.END else target.id)
                continue
            if source.kind is WorkflowNodeKind.END:
                continue
            if not edges:
                graph.add_edge(source.id, END)
                continue
            conditional = [edge for edge in edges if edge.control.type == "condition"]
            if conditional:
                if len(conditional) != len(edges):
                    raise ValueError(
                        f"node {source.id} cannot mix conditional and unconditional routes"
                    )
                route_map = {
                    edge.control.route or edge.id: (
                        END
                        if node_by_id[edge.target].kind is WorkflowNodeKind.END
                        else edge.target
                    )
                    for edge in conditional
                }
                graph.add_conditional_edges(
                    source.id,
                    _conditional_router(conditional, edge_observer),
                    route_map,
                )
                continue
            for edge in edges:
                target = node_by_id[edge.target]
                if target.kind is WorkflowNodeKind.END:
                    graph.add_edge(source.id, END)
                else:
                    incoming_unconditional[target.id].append(source.id)

        for target_id, sources in sorted(incoming_unconditional.items()):
            ordered = sorted(set(sources))
            graph.add_edge(ordered if len(ordered) > 1 else ordered[0], target_id)
        return _CompiledWorkflow(graph.compile(checkpointer=checkpointer))


def _conditional_router(
    edges: list[WorkflowEdge],
    observer: WorkflowEdgeObserver | None = None,
) -> Callable[[_WorkflowState], Awaitable[str]]:
    ordered = sorted(edges, key=lambda edge: edge.control.default)

    async def route(wrapped: _WorkflowState) -> str:
        state = wrapped["value"]
        for edge in ordered:
            if edge.control.default or _evaluate_expression(edge.control.expression or {}, state):
                if observer is not None:
                    await observer(edge, state)
                return edge.control.route or edge.id
        raise ValueError("conditional route group has no matching or default route")

    return route


def _evaluate_expression(expression: JsonObject, state: JsonObject) -> bool:
    operator = str(expression.get("operator") or "eq")
    path = str(expression.get("path") or "")
    value: object = state
    present = True
    for part in path.removeprefix("$.").split("."):
        if not part:
            continue
        if not isinstance(value, dict) or part not in value:
            present = False
            value = None
            break
        value = value[part]
    expected = expression.get("value")
    if operator == "exists":
        return present
    if operator == "eq":
        return present and value == expected
    if operator == "in":
        return present and isinstance(expected, list) and value in expected
    return False


def _prepare_node_input(
    node: WorkflowNode,
    state: JsonObject,
    incoming: list[WorkflowEdge],
    *,
    executed: frozenset[str],
    node_by_id: dict[str, WorkflowNode],
) -> JsonObject:
    prepared = dict(state)
    for name, binding in node.bindings.items():
        if name not in prepared and binding.default is not None:
            prepared[name] = binding.default
    for edge in incoming:
        source = node_by_id[edge.source]
        if source.kind is not WorkflowNodeKind.START and edge.source not in executed:
            continue
        for mapping in edge.data_mapping:
            present, value = _read_path(state, mapping.source_path)
            if present:
                _write_path(prepared, mapping.target_path, value)
            elif mapping.required:
                raise ValueError(
                    f"edge {edge.id} requires unavailable mapped value {mapping.source_path}"
                )
    return prepared


def _read_path(value: JsonObject, path: str) -> tuple[bool, object]:
    current: object = value
    for part in path.removeprefix("$.").split("."):
        if not isinstance(current, dict) or part not in current:
            return False, None
        current = current[part]
    return True, current


def _write_path(value: JsonObject, path: str, mapped: object) -> None:
    parts = path.removeprefix("$.").split(".")
    current: JsonObject = value
    for part in parts[:-1]:
        child = current.get(part)
        if not isinstance(child, dict):
            child = {}
            current[part] = child
        current = child
    current[parts[-1]] = mapped
