from __future__ import annotations

import pytest
from agent_contracts import (
    BusinessTaskType,
    DesignSolutionPayload,
    PlanSolutionPayload,
    RequirementSpec,
    ReviseSolutionPayload,
    RunSolutionPayload,
)
from agent_contracts.base import JsonObject
from agent_contracts.solutions import ManifestNode
from algorithm_core import AlgorithmExecutionContext, create_handler_registry
from algorithm_core.errors import CapabilityGapError


class SandboxObserver:
    def __init__(self) -> None:
        self.started: list[str] = []
        self.succeeded: list[str] = []
        self.failed: list[str] = []

    async def step_started(self, node: ManifestNode, input: JsonObject) -> None:
        del input
        self.started.append(node.id)

    async def step_succeeded(self, node: ManifestNode, output: JsonObject) -> None:
        del output
        self.succeeded.append(node.id)

    async def step_failed(self, node: ManifestNode, error: Exception) -> None:
        del error
        self.failed.append(node.id)


def _requirement(
    *,
    goal: str,
    output_name: str,
) -> RequirementSpec:
    return RequirementSpec(
        business_goal=goal,
        audience_roles=["业务人员"],
        input_schema={
            "type": "object",
            "properties": {"message": {"type": "string"}},
            "required": ["message"],
        },
        output_schema={
            "type": "object",
            "properties": {output_name: {}},
            "required": [output_name],
            "additionalProperties": True,
        },
    )


@pytest.mark.asyncio
async def test_planner_builds_manifest_only_from_registered_capabilities() -> None:
    handler = create_handler_registry()[BusinessTaskType.PLAN_SOLUTION]
    result = await handler.execute(
        AlgorithmExecutionContext("task", "trace"),
        PlanSolutionPayload(
            requirement=_requirement(
                goal="构建 MRONJ 风险评估和会诊结果 Agent",
                output_name="result",
            ),
            solution_version="1.0.0",
        ),
    )

    manifest = result.output["manifest"]
    assert [node["capability"]["id"] for node in manifest["nodes"]] == [
        "mronj.profile-extract",
        "structured-data.validate",
        "mronj.risk-score",
        "mronj.consultation-generate",
        "response.compose",
    ]
    assert manifest["entrypoints"][0]["name"] == "main"


@pytest.mark.asyncio
async def test_planner_reports_capability_gap_instead_of_inventing_nodes() -> None:
    handler = create_handler_registry()[BusinessTaskType.PLAN_SOLUTION]
    with pytest.raises(CapabilityGapError) as raised:
        await handler.execute(
            AlgorithmExecutionContext("task", "trace"),
            PlanSolutionPayload(
                requirement=_requirement(
                    goal="处理客户投诉并生成客服工单",
                    output_name="ticket",
                ),
                solution_version="1.0.0",
            ),
        )

    assert raised.value.expected_output == ["ticket"]


@pytest.mark.asyncio
async def test_natural_language_edit_produces_graph_commands_and_patch() -> None:
    handlers = create_handler_registry()
    planned = await handlers[BusinessTaskType.PLAN_SOLUTION].execute(
        AlgorithmExecutionContext("task", "trace"),
        PlanSolutionPayload(
            requirement=_requirement(
                goal="构建 MRONJ 风险评估和会诊结果 Agent",
                output_name="result",
            ),
            solution_version="1.0.0",
        ),
    )

    revised = await handlers[BusinessTaskType.REVISE_SOLUTION].execute(
        AlgorithmExecutionContext("task", "trace"),
        ReviseSolutionPayload(
            base_revision=1,
            manifest=planned.output["manifest"],
            instruction="将 response_compose 超时设置为 90 秒",
        ),
    )

    assert revised.output["commands"][0]["command"] == "update_node_config"
    node = next(
        item for item in revised.output["manifest"]["nodes"] if item["id"] == "response_compose"
    )
    assert node["timeout_seconds"] == 90


@pytest.mark.asyncio
async def test_design_turn_removes_consultation_path_and_changes_required_output() -> None:
    handlers = create_handler_registry()
    source_requirement = _requirement(
        goal="构建 MRONJ 风险评估和会诊结果 Agent",
        output_name="result",
    )
    planned = await handlers[BusinessTaskType.PLAN_SOLUTION].execute(
        AlgorithmExecutionContext("plan", "trace"),
        PlanSolutionPayload(
            requirement=source_requirement,
            solution_version="1.0.0",
        ),
    )

    revised = await handlers[BusinessTaskType.DESIGN_SOLUTION].execute(
        AlgorithmExecutionContext("design", "trace"),
        DesignSolutionPayload(
            requirement=source_requirement,
            requirement_version=1,
            manifest_revision=1,
            user_message="我不想生成会诊建议",
            manifest=planned.output["manifest"],
            solution_version="1.0.0",
        ),
    )

    requirement = revised.output["requirement"]
    assert requirement["output_schema"]["required"] == ["risk_assessment"]
    assert requirement["confirmed_information"]["excluded_outputs"] == ["consultation"]
    proposal = revised.output["proposal"]
    assert proposal is not None
    assert [command["node_id"] for command in proposal["commands"]] == [
        "mronj_consultation-generate",
        "response_compose",
    ]
    assert [node["capability"]["id"] for node in proposal["manifest"]["nodes"]] == [
        "mronj.profile-extract",
        "structured-data.validate",
        "mronj.risk-score",
    ]
    assert proposal["validation"]["valid"] is True


@pytest.mark.asyncio
async def test_initial_risk_only_design_skips_consultation_capabilities() -> None:
    handler = create_handler_registry()[BusinessTaskType.DESIGN_SOLUTION]
    source_requirement = _requirement(
        goal="构建 MRONJ 风险评估 Agent，不生成会诊建议，只输出风险评估",
        output_name="result",
    )

    designed = await handler.execute(
        AlgorithmExecutionContext("design", "trace"),
        DesignSolutionPayload(
            requirement=source_requirement,
            requirement_version=1,
            manifest_revision=0,
            user_message=source_requirement.business_goal,
            solution_version="1.0.0",
        ),
    )

    proposal = designed.output["proposal"]
    assert proposal is not None
    assert [node["capability"]["id"] for node in proposal["manifest"]["nodes"]] == [
        "mronj.profile-extract",
        "structured-data.validate",
        "mronj.risk-score",
    ]


@pytest.mark.asyncio
async def test_paper_design_does_not_inherit_mronj_risk_only_semantics() -> None:
    handler = create_handler_registry()[BusinessTaskType.DESIGN_SOLUTION]
    source_requirement = _requirement(
        goal="分析上传的论文，生成可追溯结构化知识、证据链和谱系图，不生成会诊建议",
        output_name="result",
    )

    designed = await handler.execute(
        AlgorithmExecutionContext("design-paper", "trace"),
        DesignSolutionPayload(
            requirement=source_requirement,
            requirement_version=1,
            manifest_revision=0,
            user_message=source_requirement.business_goal,
            solution_version="1.0.0",
        ),
    )

    requirement = designed.output["requirement"]
    assert requirement["input_schema"]["required"] == ["paper_source"]
    assert requirement["output_schema"]["required"] == ["result"]
    assert "不生成会诊建议，仅输出风险评估" not in requirement["business_rules"]
    proposal = designed.output["proposal"]
    assert proposal is not None
    assert proposal["validation"]["valid"] is True
    assert [node["capability"]["id"] for node in proposal["manifest"]["nodes"]] == [
        "paper.ingest",
        "paper.structure-parse",
        "paper.chunk-understand",
        "paper.section-analyze",
        "paper.relation-analyze",
        "paper.extraction-build",
        "paper.knowledge-build",
        "paper.graph-build",
        "paper.synthesize",
        "paper.export",
    ]


@pytest.mark.asyncio
async def test_risk_only_manifest_runs_as_a_three_step_sandbox() -> None:
    handlers = create_handler_registry()
    source_requirement = _requirement(
        goal="构建 MRONJ 风险评估和会诊结果 Agent",
        output_name="result",
    )
    planned = await handlers[BusinessTaskType.PLAN_SOLUTION].execute(
        AlgorithmExecutionContext("plan", "trace"),
        PlanSolutionPayload(
            requirement=source_requirement,
            solution_version="1.0.0",
        ),
    )
    revised = await handlers[BusinessTaskType.DESIGN_SOLUTION].execute(
        AlgorithmExecutionContext("design", "trace"),
        DesignSolutionPayload(
            requirement=source_requirement,
            requirement_version=1,
            manifest_revision=1,
            user_message="我不想生成会诊建议",
            manifest=planned.output["manifest"],
            solution_version="1.0.0",
        ),
    )
    proposal = revised.output["proposal"]
    assert proposal is not None

    observer = SandboxObserver()
    sandbox = await handlers[BusinessTaskType.RUN_SOLUTION].execute(
        AlgorithmExecutionContext(
            "sandbox",
            "trace",
            observer=observer,
        ),
        RunSolutionPayload(
            manifest=proposal["manifest"],
            entrypoint="main",
            input={"message": "患者62岁，肺癌，使用贝伐珠单抗，拔牙后创口不愈并出现骨暴露。"},
        ),
    )

    assert "risk_assessment" in sandbox.output
    assert "consultation" not in sandbox.output
    assert observer.started == [
        "mronj_profile-extract",
        "structured-data_validate",
        "mronj_risk-score",
    ]
    assert observer.succeeded == observer.started
    assert observer.failed == []


@pytest.mark.asyncio
async def test_dynamic_agent_executes_only_locked_capabilities() -> None:
    handlers = create_handler_registry()
    planned = await handlers[BusinessTaskType.PLAN_SOLUTION].execute(
        AlgorithmExecutionContext("task", "trace"),
        PlanSolutionPayload(
            requirement=_requirement(
                goal="动态选择 MRONJ 原子能力完成风险评估",
                output_name="risk_assessment",
            ),
            solution_version="1.0.0",
        ),
    )
    manifest = planned.output["manifest"]
    assert manifest["nodes"][0]["capability"]["id"] == "control.dynamic-agent"

    result = await handlers[BusinessTaskType.RUN_SOLUTION].execute(
        AlgorithmExecutionContext("run", "trace"),
        RunSolutionPayload(
            manifest=manifest,
            entrypoint="main",
            input={"message": "贝伐珠单抗治疗期间拔牙后创口不愈。"},
        ),
    )

    assert "risk_assessment" in result.output
