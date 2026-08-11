import pytest
from agent_contracts import (
    AgentRuntimeRequest,
    AgentToolLock,
    BusinessStageSpec,
    ConstrainedAgentSpec,
    HumanTaskTemplate,
)
from agent_runtime_service import ConstrainedAgentRuntime

HASH = "a" * 64


class SequenceModel:
    def __init__(self, actions: list[dict[str, object]]) -> None:
        self.actions = actions

    async def next_step(self, **_: object) -> dict[str, object]:
        return self.actions.pop(0)


def request(*, approved: bool = True) -> AgentRuntimeRequest:
    stage = BusinessStageSpec(
        id="stage_one",
        name="Stage",
        objective="produce result",
        output_schema={
            "type": "object",
            "properties": {"result": {"type": "string"}},
            "required": ["result"],
        },
        human_task_template=HumanTaskTemplate(title="human"),
        source_message_ids=["message-1"],
    )
    return AgentRuntimeRequest(
        run_id="run-1",
        stage=stage,
        agent=ConstrainedAgentSpec(
            id="agent-1",
            stage_id=stage.id,
            objective=stage.objective,
            approved=approved,
            tool_allowlist=[
                AgentToolLock(
                    tool_id="lookup",
                    version="1.0.0",
                    sha256=HASH,
                    side_effect="read",
                    provider_kind="function",
                )
            ],
        ),
        production=True,
    )


@pytest.mark.asyncio
async def test_agent_runtime_enforces_hash_lock_and_output_schema() -> None:
    model = SequenceModel(
        [
            {
                "action": "CALL_TOOL",
                "tool_id": "lookup",
                "tool_version": "1.0.0",
                "tool_sha256": HASH,
                "input": {},
            },
            {"action": "COMPLETE", "output": {"result": "ok"}},
        ]
    )

    async def lookup(_: dict[str, object]) -> dict[str, object]:
        return {"source": "locked"}

    result = await ConstrainedAgentRuntime(
        model, {("lookup", "1.0.0", HASH): lookup}
    ).execute(request())
    assert result.status == "SUCCEEDED"
    assert result.tool_calls == 1


@pytest.mark.asyncio
async def test_agent_runtime_forbids_production_graph_mutation() -> None:
    result = await ConstrainedAgentRuntime(
        SequenceModel([{"action": "COMPLETE", "output": {"graph": {}}}]), {}
    ).execute(request())
    assert result.status == "FAILED"
    assert "top-level graph" in (result.reason or "")
