import pytest
from agent_contracts import (
    ExecuteWorkflowSandboxRequest,
    WorkflowDraft,
    WorkflowEdge,
    WorkflowEntrypoint,
    WorkflowGraph,
    WorkflowNode,
    WorkflowNodeKind,
    WorkflowNodeRef,
)
from runtime_api.sandbox import WorkflowSandboxExecutor


def _draft() -> WorkflowDraft:
    return WorkflowDraft(
        id="draft-test-1",
        session_id="session-test-1",
        graph=WorkflowGraph(
            id="sandbox-test",
            name="Sandbox test",
            entrypoints=[
                WorkflowEntrypoint(
                    id="main",
                    start_node="start",
                    input_schema={
                        "type": "object",
                        "properties": {"query": {"type": "string"}},
                        "required": ["query"],
                    },
                    output_schema={
                        "type": "object",
                        "properties": {"result": {"type": "string"}},
                        "required": ["result"],
                    },
                )
            ],
            nodes=[
                WorkflowNode(
                    id="start",
                    kind=WorkflowNodeKind.START,
                    output_schema={
                        "type": "object",
                        "properties": {"query": {"type": "string"}},
                        "required": ["query"],
                    },
                ),
                WorkflowNode(
                    id="analyze",
                    kind=WorkflowNodeKind.CAPABILITY,
                    ref=WorkflowNodeRef(id="test.analyze", version="1.0.0"),
                    input_schema={
                        "type": "object",
                        "properties": {"query": {"type": "string"}},
                        "required": ["query"],
                    },
                    output_schema={
                        "type": "object",
                        "properties": {"result": {"type": "string"}},
                        "required": ["result"],
                    },
                ),
                WorkflowNode(id="end", kind=WorkflowNodeKind.END),
            ],
            edges=[
                WorkflowEdge(id="start_analyze", source="start", target="analyze"),
                WorkflowEdge(id="analyze_end", source="analyze", target="end"),
            ],
        ),
    )


@pytest.mark.asyncio
async def test_contract_sandbox_uses_runtime_compiler_and_records_nodes() -> None:
    result = await WorkflowSandboxExecutor().execute(
        ExecuteWorkflowSandboxRequest(
            workspace_id="workspace-1",
            draft=_draft(),
            input={"query": "test"},
        )
    )

    assert result.status == "SUCCEEDED"
    assert result.output["result"] == "sandbox:result"
    assert [item.node_id for item in result.node_runs] == ["analyze"]


@pytest.mark.asyncio
async def test_contract_sandbox_rejects_missing_required_input() -> None:
    result = await WorkflowSandboxExecutor().execute(
        ExecuteWorkflowSandboxRequest(
            workspace_id="workspace-1",
            draft=_draft(),
            input={},
        )
    )

    assert result.status == "FAILED"
    assert "query" in result.validation_errors[0]
