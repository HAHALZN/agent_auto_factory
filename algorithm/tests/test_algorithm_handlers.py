from __future__ import annotations

import pytest
from agent_contracts import BusinessTaskType, RunSolutionPayload
from agent_contracts.base import JsonObject
from agent_contracts.solutions import ManifestNode
from algorithm_core import AlgorithmExecutionContext
from algorithm_core.handlers import RunSolutionHandler
from builder_api.manifest_factory import build_mronj_manifest


class RecordingObserver:
    def __init__(self) -> None:
        self.started: list[str] = []
        self.succeeded: list[str] = []
        self.failed: list[str] = []

    async def step_started(self, node: ManifestNode, input: JsonObject) -> None:
        del input
        self.started.append(node.id)

    async def step_succeeded(
        self,
        node: ManifestNode,
        output: JsonObject,
    ) -> None:
        del output
        self.succeeded.append(node.id)

    async def step_failed(self, node: ManifestNode, error: Exception) -> None:
        del error
        self.failed.append(node.id)


@pytest.mark.asyncio
async def test_runtime_handler_executes_manifest_and_observes_steps() -> None:
    observer = RecordingObserver()
    result = await RunSolutionHandler().execute(
        AlgorithmExecutionContext(
            algorithm_task_id="algorithm-task",
            trace_id="trace",
            observer=observer,
        ),
        RunSolutionPayload(
            manifest=build_mronj_manifest(),
            entrypoint="consult_text",
            input={
                "message": "肺癌患者使用贝伐珠单抗，拔牙后创口不愈并有骨暴露。",
            },
        ),
    )

    assert result.output["schema_version"] == "mronj.result.v1"
    assert observer.started
    assert observer.started == observer.succeeded
    assert not observer.failed


def test_runtime_handler_declares_the_shared_task_type() -> None:
    assert RunSolutionHandler.task_type is BusinessTaskType.RUN_SOLUTION
