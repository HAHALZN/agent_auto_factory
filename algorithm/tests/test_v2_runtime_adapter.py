import pytest
from agent_contracts import (
    WorkflowControl,
    WorkflowEdge,
    WorkflowEntrypoint,
    WorkflowGraph,
    WorkflowNode,
    WorkflowNodeKind,
    WorkflowNodeRef,
)
from algorithm_runtime_engine import LangGraphWorkflowCompiler


@pytest.mark.asyncio
async def test_langgraph_adapter_executes_shared_workflow_graph() -> None:
    graph = WorkflowGraph(
        id="runtime-adapter-test",
        name="Runtime adapter test",
        entrypoints=[WorkflowEntrypoint(id="main", start_node="start")],
        nodes=[
            WorkflowNode(id="start", kind=WorkflowNodeKind.START),
            WorkflowNode(
                id="produce",
                kind=WorkflowNodeKind.CAPABILITY,
                ref=WorkflowNodeRef(id="test.produce", version="1.0.0"),
                output_schema={
                    "type": "object",
                    "properties": {"result": {"type": "string"}},
                    "required": ["result"],
                },
            ),
            WorkflowNode(id="end", kind=WorkflowNodeKind.END),
        ],
        edges=[
            WorkflowEdge(id="start_to_produce", source="start", target="produce"),
            WorkflowEdge(
                id="produce_to_end",
                source="produce",
                target="end",
                control=WorkflowControl(type="success"),
            ),
        ],
    )

    async def invoke(node: WorkflowNode, state: dict[str, object]) -> dict[str, object]:
        assert node.id == "produce"
        return {**state, "result": "ok"}

    compiled = LangGraphWorkflowCompiler().compile(
        workflow=graph,
        entrypoint="main",
        invoker=invoke,
    )
    assert await compiled.ainvoke({"input": "value"}) == {
        "input": "value",
        "result": "ok",
    }
