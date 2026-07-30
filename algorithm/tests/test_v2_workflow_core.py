from agent_contracts import (
    WorkflowControl,
    WorkflowEdge,
    WorkflowEntrypoint,
    WorkflowGraph,
    WorkflowNode,
    WorkflowNodeKind,
)
from workflow_core import ExecutionPlanCompiler, GraphValidator


def test_v2_graph_compiles_runtime_neutral_execution_plan() -> None:
    graph = WorkflowGraph(
        id="document-analysis",
        name="Document analysis",
        entrypoints=[WorkflowEntrypoint(id="default", start_node="start")],
        nodes=[
            WorkflowNode(id="start", kind=WorkflowNodeKind.START),
            WorkflowNode(
                id="analyze",
                kind=WorkflowNodeKind.CAPABILITY,
                ref={"id": "document.analyze", "version": "1.0.0"},
                output_schema={
                    "type": "object",
                    "properties": {"result": {}},
                    "required": ["result"],
                },
            ),
            WorkflowNode(id="end", kind=WorkflowNodeKind.END),
        ],
        edges=[
            WorkflowEdge(id="start_analyze", source="start", target="analyze"),
            WorkflowEdge(id="analyze_end", source="analyze", target="end"),
        ],
    )

    report = GraphValidator().validate(graph)
    plan = ExecutionPlanCompiler().compile(graph, entrypoint_id="default")

    assert report.valid
    assert plan.ordered_node_ids == ["start", "analyze", "end"]


def test_v2_graph_rejects_condition_edges_without_router() -> None:
    graph = WorkflowGraph(
        id="invalid-route",
        name="Invalid route",
        entrypoints=[WorkflowEntrypoint(id="default", start_node="start")],
        nodes=[
            WorkflowNode(id="start", kind=WorkflowNodeKind.START),
            WorkflowNode(id="left", kind=WorkflowNodeKind.END),
            WorkflowNode(id="right", kind=WorkflowNodeKind.END),
        ],
        edges=[
            WorkflowEdge(
                id="start_left",
                source="start",
                target="left",
                control=WorkflowControl(type="condition", route="left"),
            ),
            WorkflowEdge(
                id="start_right",
                source="start",
                target="right",
                control=WorkflowControl(type="condition", route="right", default=True),
            ),
        ],
    )

    report = GraphValidator().validate(graph)

    assert not report.valid
    assert "non-router node start cannot emit condition edges" in report.errors


def test_conditional_paths_propagate_must_and_may_fields_separately() -> None:
    graph = WorkflowGraph(
        id="path-sensitive",
        name="Path-sensitive flow",
        entrypoints=[WorkflowEntrypoint(id="default", start_node="start")],
        nodes=[
            WorkflowNode(id="start", kind=WorkflowNodeKind.START),
            WorkflowNode(id="route", kind=WorkflowNodeKind.ROUTER),
            WorkflowNode(
                id="left",
                kind=WorkflowNodeKind.CAPABILITY,
                ref={"id": "left.producer", "version": "1.0.0"},
                output_schema={
                    "type": "object",
                    "properties": {"left_only": {}},
                    "required": ["left_only"],
                },
            ),
            WorkflowNode(
                id="right",
                kind=WorkflowNodeKind.CAPABILITY,
                ref={"id": "right.noop", "version": "1.0.0"},
            ),
            WorkflowNode(
                id="consume",
                kind=WorkflowNodeKind.CAPABILITY,
                ref={"id": "consumer", "version": "1.0.0"},
                input_schema={
                    "type": "object",
                    "properties": {"left_only": {}},
                    "required": ["left_only"],
                },
            ),
            WorkflowNode(id="end", kind=WorkflowNodeKind.END),
        ],
        edges=[
            WorkflowEdge(id="start_route", source="start", target="route"),
            WorkflowEdge(
                id="route_left",
                source="route",
                target="left",
                control=WorkflowControl(
                    type="condition",
                    route="left",
                    expression={"path": "$.use_left", "operator": "eq", "value": True},
                ),
            ),
            WorkflowEdge(
                id="route_right",
                source="route",
                target="right",
                control=WorkflowControl(type="condition", route="right", default=True),
            ),
            WorkflowEdge(id="left_consume", source="left", target="consume"),
            WorkflowEdge(id="right_consume", source="right", target="consume"),
            WorkflowEdge(id="consume_end", source="consume", target="end"),
        ],
    )

    report = GraphValidator().validate(graph)

    assert "left_only" in report.may_available["consume"]
    assert "left_only" not in report.must_available["consume"]
    assert "node consume may miss required inputs: left_only" in report.errors
