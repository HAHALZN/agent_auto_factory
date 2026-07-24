from __future__ import annotations

import pytest
from agent_contracts import (
    AgentAdvisorFocus,
    BusinessTaskType,
    DesignSolutionPayload,
    DesignTurnIntent,
    PlanSolutionPayload,
    RequirementSpec,
    ReviseSolutionPayload,
    RunSolutionPayload,
)
from agent_contracts.base import JsonObject
from agent_contracts.solutions import ManifestNode
from algorithm_core import AlgorithmExecutionContext, create_handler_registry
from algorithm_core.capability_qa import DesignTurnIntentClassifier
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


class PaperPlanningModelMustNotRun:
    async def normalize(self, requirement: RequirementSpec) -> object:
        del requirement
        raise AssertionError("paper planning must not call the model normalizer")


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
async def test_paper_planning_does_not_wait_for_model_normalization() -> None:
    handler = create_handler_registry(
        planning_model=PaperPlanningModelMustNotRun(),  # type: ignore[arg-type]
    )[BusinessTaskType.DESIGN_SOLUTION]
    result = await handler.execute(
        AlgorithmExecutionContext("paper-with-model-configured", "trace"),
        DesignSolutionPayload(
            requirement=_requirement(
                goal="分析上传的论文并生成完整分析结果",
                output_name="result",
            ),
            requirement_version=1,
            manifest_revision=0,
            user_message="分析上传的论文并生成完整分析结果",
            solution_version="1.0.0",
        ),
    )

    assert result.output["response_kind"] == "GRAPH_EDIT_PROPOSAL"
    assert result.output["proposal"]["validation"]["valid"] is True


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


def test_selected_capability_questions_are_conservatively_separated_from_edits() -> None:
    classifier = DesignTurnIntentClassifier()

    hypothetical = classifier.classify(
        "删除这个节点会有什么影响？",
        selected_node_ids=["mronj_risk-score"],
    )
    imperative = classifier.classify(
        "请删除这个节点",
        selected_node_ids=["mronj_risk-score"],
    )
    ambiguous = classifier.classify(
        "能不能删除这个节点",
        selected_node_ids=["mronj_risk-score"],
    )
    colloquial = classifier.classify(
        "这个节点可以删除么",
        selected_node_ids=["mronj_risk-score"],
    )
    modal = classifier.classify(
        "这个节点可以删除吗",
        selected_node_ids=["mronj_risk-score"],
    )

    assert hypothetical.intent is DesignTurnIntent.ASK_CAPABILITY
    assert ambiguous.intent is DesignTurnIntent.ASK_CAPABILITY
    assert colloquial.intent is DesignTurnIntent.ASK_CAPABILITY
    assert modal.intent is DesignTurnIntent.ASK_CAPABILITY
    assert imperative.intent is DesignTurnIntent.EDIT_GRAPH


@pytest.mark.asyncio
async def test_selected_capability_question_returns_read_only_grounded_answer() -> None:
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

    answered = await handlers[BusinessTaskType.DESIGN_SOLUTION].execute(
        AlgorithmExecutionContext("question", "trace"),
        DesignSolutionPayload(
            requirement=source_requirement,
            requirement_version=1,
            manifest_revision=1,
            user_message="这个节点可以删除么",
            selected_node_ids=["mronj_risk-score"],
            manifest=planned.output["manifest"],
            solution_version="1.0.0",
        ),
    )

    assert answered.output["response_kind"] == "CAPABILITY_ANSWER"
    assert answered.output["proposal"] is None
    assert answered.output["requirement"] == source_requirement.model_dump(mode="json")
    capability_answer = answered.output["capability_answer"]
    assert capability_answer["capability_refs"][0]["id"] == "mronj.risk-score"
    assert "risk_assessment" in capability_answer["produced_outputs"]
    assert any(
        "mronj_consultation-generate" in impact
        for impact in capability_answer["removal_impact"]
    )
    assert "删除影响" in answered.output["assistant_message"]


@pytest.mark.asyncio
async def test_capability_question_rejects_unknown_selected_node() -> None:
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

    with pytest.raises(ValueError, match="selected nodes are not"):
        await handlers[BusinessTaskType.DESIGN_SOLUTION].execute(
            AlgorithmExecutionContext("question", "trace"),
            DesignSolutionPayload(
                requirement=source_requirement,
                requirement_version=1,
                manifest_revision=1,
                user_message="这个能力有什么作用？",
                selected_node_ids=["missing-node"],
                manifest=planned.output["manifest"],
                solution_version="1.0.0",
            ),
        )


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
        "artifact.bind",
        "artifact.inspect",
        "document.extract",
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
async def test_paper_design_excludes_knowledge_pipeline_when_business_user_requests_it() -> None:
    handler = create_handler_registry()[BusinessTaskType.DESIGN_SOLUTION]
    requirement = _requirement(
        goal="分析上传的论文，但不包含知识解析，只需要结构和章节分析结果",
        output_name="result",
    )

    designed = await handler.execute(
        AlgorithmExecutionContext("design-section-paper", "trace"),
        DesignSolutionPayload(
            requirement=requirement,
            requirement_version=1,
            manifest_revision=0,
            user_message=requirement.business_goal,
            solution_version="1.0.0",
        ),
    )

    assert designed.output["requirement"]["confirmed_information"]["excluded_outputs"] == [
        "knowledge_statements",
        "evidence_links",
        "lineage_dag",
    ]
    proposal = designed.output["proposal"]
    assert proposal["validation"]["valid"] is True
    assert [node["capability"]["id"] for node in proposal["manifest"]["nodes"]] == [
        "artifact.bind",
        "artifact.inspect",
        "document.extract",
        "paper.ingest",
        "paper.structure-parse",
        "paper.chunk-understand",
        "paper.section-analyze",
        "paper.section-synthesize",
        "paper.export",
    ]


@pytest.mark.asyncio
async def test_paper_qa_replaces_full_pipeline_with_section_only_candidate() -> None:
    handler = create_handler_registry()[BusinessTaskType.DESIGN_SOLUTION]
    requirement = _requirement(
        goal="分析上传的论文并生成完整分析结果",
        output_name="result",
    )
    designed = await handler.execute(
        AlgorithmExecutionContext("design-full-paper", "trace"),
        DesignSolutionPayload(
            requirement=requirement,
            requirement_version=1,
            manifest_revision=0,
            user_message=requirement.business_goal,
            solution_version="1.0.0",
        ),
    )

    revised = await handler.execute(
        AlgorithmExecutionContext("revise-section-paper", "trace"),
        DesignSolutionPayload(
            requirement=RequirementSpec.model_validate(designed.output["requirement"]),
            requirement_version=2,
            manifest_revision=1,
            manifest=designed.output["proposal"]["manifest"],
            user_message="不包含知识解析，只保留论文结构和章节分析",
            solution_version="1.0.0",
        ),
    )

    assert revised.output["response_kind"] == "GRAPH_EDIT_PROPOSAL"
    proposal = revised.output["proposal"]
    assert proposal["validation"]["valid"] is True
    assert proposal["patch"][0]["path"] == ""
    capabilities = [
        node["capability"]["id"] for node in proposal["manifest"]["nodes"]
    ]
    assert capabilities == [
        "artifact.bind",
        "artifact.inspect",
        "document.extract",
        "paper.ingest",
        "paper.structure-parse",
        "paper.chunk-understand",
        "paper.section-analyze",
        "paper.section-synthesize",
        "paper.export",
    ]
    assert "paper.knowledge-build" not in capabilities
    assert "paper.graph-build" not in capabilities


@pytest.mark.asyncio
async def test_smart_delete_analyzes_knowledge_dependencies_and_offers_valid_repair() -> None:
    handlers = create_handler_registry()
    requirement = _requirement(
        goal="分析上传的论文并生成完整分析结果",
        output_name="result",
    )
    designed = await handlers[BusinessTaskType.DESIGN_SOLUTION].execute(
        AlgorithmExecutionContext("design-smart-delete", "trace"),
        DesignSolutionPayload(
            requirement=requirement,
            requirement_version=1,
            manifest_revision=0,
            user_message=requirement.business_goal,
            solution_version="1.0.0",
        ),
    )
    manifest = designed.output["proposal"]["manifest"]

    analyzed = await handlers[BusinessTaskType.DESIGN_SOLUTION].execute(
        AlgorithmExecutionContext("analyze-smart-delete", "trace"),
        DesignSolutionPayload(
            requirement=requirement,
            requirement_version=1,
            manifest_revision=1,
            manifest=manifest,
            user_message="请智能删除这个知识解析节点，并提示相关流程调整方案",
            selected_node_ids=["paper_07_knowledge_build"],
            solution_version="1.0.0",
        ),
    )

    assert analyzed.output["response_kind"] == "SMART_DELETE_ANALYSIS"
    assert analyzed.output["proposal"] is None
    analysis = analyzed.output["smart_delete_analysis"]
    assert "paper_08_graph_build" in analysis["impact"]["directly_affected_nodes"]
    assert "paper_08_graph_build" in analysis["impact"]["missing_inputs"]
    assert analysis["options"]
    recommended = next(option for option in analysis["options"] if option["recommended"])
    assert recommended["validation"]["valid"] is True
    assert recommended["strategy"] == "RELAX_OUTPUT"
    capabilities = [
        node["capability"]["id"] for node in recommended["manifest"]["nodes"]
    ]
    assert capabilities == [
        "artifact.bind",
        "artifact.inspect",
        "document.extract",
        "paper.ingest",
        "paper.structure-parse",
        "paper.chunk-understand",
        "paper.section-analyze",
        "paper.export",
        "paper.section-synthesize",
    ]
    assert set(recommended["removed_nodes"]) == {
        "paper_05_relation_analyze",
        "paper_06_extraction_build",
        "paper_07_knowledge_build",
        "paper_08_graph_build",
        "paper_09_synthesize",
    }


@pytest.mark.asyncio
async def test_smart_delete_commands_pass_existing_revision_pipeline() -> None:
    handlers = create_handler_registry()
    requirement = _requirement(
        goal="分析上传的论文并生成完整分析结果",
        output_name="result",
    )
    designed = await handlers[BusinessTaskType.DESIGN_SOLUTION].execute(
        AlgorithmExecutionContext("design-delete-revision", "trace"),
        DesignSolutionPayload(
            requirement=requirement,
            requirement_version=1,
            manifest_revision=0,
            user_message=requirement.business_goal,
            solution_version="1.0.0",
        ),
    )
    manifest = designed.output["proposal"]["manifest"]
    analyzed = await handlers[BusinessTaskType.DESIGN_SOLUTION].execute(
        AlgorithmExecutionContext("analyze-delete-revision", "trace"),
        DesignSolutionPayload(
            requirement=requirement,
            requirement_version=1,
            manifest_revision=1,
            manifest=manifest,
            user_message="请删除这个节点，只保留结构和章节分析",
            selected_node_ids=["paper_07_knowledge_build"],
            solution_version="1.0.0",
        ),
    )
    option = next(
        item
        for item in analyzed.output["smart_delete_analysis"]["options"]
        if item["strategy"] == "RELAX_OUTPUT"
    )

    revised = await handlers[BusinessTaskType.REVISE_SOLUTION].execute(
        AlgorithmExecutionContext("apply-delete-revision", "trace"),
        ReviseSolutionPayload(
            base_revision=1,
            manifest=manifest,
            commands=option["commands"],
        ),
    )

    assert revised.output["validation"]["valid"] is True
    assert {
        node["capability"]["id"] for node in revised.output["manifest"]["nodes"]
    } == {
        "artifact.bind",
        "artifact.inspect",
        "document.extract",
        "paper.ingest",
        "paper.structure-parse",
        "paper.chunk-understand",
        "paper.section-analyze",
        "paper.section-synthesize",
        "paper.export",
    }


@pytest.mark.asyncio
async def test_smart_delete_protects_paper_boundary_nodes() -> None:
    handler = create_handler_registry()[BusinessTaskType.DESIGN_SOLUTION]
    requirement = _requirement(
        goal="分析上传的论文并生成完整分析结果",
        output_name="result",
    )
    designed = await handler.execute(
        AlgorithmExecutionContext("design-protected-delete", "trace"),
        DesignSolutionPayload(
            requirement=requirement,
            requirement_version=1,
            manifest_revision=0,
            user_message=requirement.business_goal,
            solution_version="1.0.0",
        ),
    )
    analyzed = await handler.execute(
        AlgorithmExecutionContext("analyze-protected-delete", "trace"),
        DesignSolutionPayload(
            requirement=requirement,
            requirement_version=1,
            manifest_revision=1,
            manifest=designed.output["proposal"]["manifest"],
            user_message="请智能删除该节点",
            selected_node_ids=["paper_01_ingest"],
            solution_version="1.0.0",
        ),
    )

    analysis = analyzed.output["smart_delete_analysis"]
    assert analysis["options"] == []
    assert any("流程入口" in reason for reason in analysis["impact"]["protected_reasons"])
    assert any("平台边界" in reason for reason in analysis["impact"]["protected_reasons"])


@pytest.mark.asyncio
async def test_smart_delete_respects_instruction_to_preserve_knowledge_outputs() -> None:
    handler = create_handler_registry()[BusinessTaskType.DESIGN_SOLUTION]
    requirement = _requirement(
        goal="分析上传的论文并生成完整分析结果",
        output_name="result",
    )
    designed = await handler.execute(
        AlgorithmExecutionContext("design-preserved-delete", "trace"),
        DesignSolutionPayload(
            requirement=requirement,
            requirement_version=1,
            manifest_revision=0,
            user_message=requirement.business_goal,
            solution_version="1.0.0",
        ),
    )
    analyzed = await handler.execute(
        AlgorithmExecutionContext("analyze-preserved-delete", "trace"),
        DesignSolutionPayload(
            requirement=requirement,
            requirement_version=1,
            manifest_revision=1,
            manifest=designed.output["proposal"]["manifest"],
            user_message="请删除这个节点，但必须保留完整知识输出",
            selected_node_ids=["paper_07_knowledge_build"],
            solution_version="1.0.0",
        ),
    )

    options = analyzed.output["smart_delete_analysis"]["options"]
    assert all(option["strategy"] != "RELAX_OUTPUT" for option in options)


@pytest.mark.asyncio
async def test_selected_paper_capability_open_configuration_can_be_changed_by_chat() -> None:
    handler = create_handler_registry()[BusinessTaskType.DESIGN_SOLUTION]
    requirement = _requirement(
        goal="分析上传的论文并生成可追溯结构化结果",
        output_name="result",
    )
    designed = await handler.execute(
        AlgorithmExecutionContext("design-paper", "trace"),
        DesignSolutionPayload(
            requirement=requirement,
            requirement_version=1,
            manifest_revision=0,
            user_message=requirement.business_goal,
            solution_version="1.0.0",
        ),
    )
    manifest = designed.output["proposal"]["manifest"]

    configured = await handler.execute(
        AlgorithmExecutionContext("configure-paper", "trace"),
        DesignSolutionPayload(
            requirement=requirement,
            requirement_version=1,
            manifest_revision=1,
            manifest=manifest,
            user_message=(
                "输出中文，进行深度分析，置信度阈值为 80%，"
                "每条知识最多 2 条证据"
            ),
            selected_node_ids=["paper_07_knowledge_build"],
            solution_version="1.0.0",
        ),
    )

    assert configured.output["response_kind"] == "GRAPH_EDIT_PROPOSAL"
    proposal = configured.output["proposal"]
    assert proposal["validation"]["valid"] is True
    assert proposal["commands"][0]["command"] == "update_node_config"
    node = next(
        item
        for item in proposal["manifest"]["nodes"]
        if item["id"] == "paper_07_knowledge_build"
    )
    assert node["config"]["output_language"] == "zh-CN"
    assert node["config"]["analysis_depth"] == "deep"
    assert node["config"]["confidence_threshold"] == 0.8
    assert node["config"]["max_evidence_links"] == 2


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


@pytest.mark.asyncio
async def test_dynamic_agent_filters_fixed_boundary_and_background_capabilities() -> None:
    handler = create_handler_registry()[BusinessTaskType.PLAN_SOLUTION]
    result = await handler.execute(
        AlgorithmExecutionContext("plan", "trace"),
        PlanSolutionPayload(
            requirement=_requirement(
                goal="动态选择 MRONJ 原子能力完成风险评估",
                output_name="result",
            ),
            solution_version="1.0.0",
        ),
    )

    allowed = {
        item["id"] for item in result.output["manifest"]["nodes"][0]["allowed_capabilities"]
    }
    assert "paper.ingest" not in allowed
    assert "paper.structure-parse" not in allowed
    assert "paper.export" not in allowed


@pytest.mark.asyncio
async def test_selected_dynamic_agent_can_be_explained_without_mutating_graph() -> None:
    handlers = create_handler_registry()
    requirement = _requirement(
        goal="动态选择 MRONJ 原子能力完成风险评估",
        output_name="risk_assessment",
    )
    planned = await handlers[BusinessTaskType.PLAN_SOLUTION].execute(
        AlgorithmExecutionContext("plan", "trace"),
        PlanSolutionPayload(requirement=requirement, solution_version="1.0.0"),
    )

    result = await handlers[BusinessTaskType.DESIGN_SOLUTION].execute(
        AlgorithmExecutionContext("design", "trace"),
        DesignSolutionPayload(
            requirement=requirement,
            requirement_version=1,
            manifest=planned.output["manifest"],
            manifest_revision=1,
            user_message="这个 Agent 负责什么，可以使用哪些能力？",
            selected_node_ids=["dynamic_agent"],
        ),
    )

    assert result.output["response_kind"] == "AGENT_ANSWER"
    assert result.output["proposal"] is None
    assert result.output["agent_answer"]["max_steps"] == 12
    assert result.output["agent_answer"]["allowed_capabilities"]


@pytest.mark.asyncio
async def test_selected_dynamic_agent_budget_edit_creates_proposal() -> None:
    handlers = create_handler_registry()
    requirement = _requirement(
        goal="动态选择 MRONJ 原子能力完成风险评估",
        output_name="risk_assessment",
    )
    planned = await handlers[BusinessTaskType.PLAN_SOLUTION].execute(
        AlgorithmExecutionContext("plan", "trace"),
        PlanSolutionPayload(requirement=requirement, solution_version="1.0.0"),
    )

    result = await handlers[BusinessTaskType.DESIGN_SOLUTION].execute(
        AlgorithmExecutionContext("design", "trace"),
        DesignSolutionPayload(
            requirement=requirement,
            requirement_version=1,
            manifest=planned.output["manifest"],
            manifest_revision=1,
            user_message="将这个 Agent 的最大步骤设置为 5",
            selected_node_ids=["dynamic_agent"],
        ),
    )

    proposal = result.output["proposal"]
    assert result.output["response_kind"] == "GRAPH_EDIT_PROPOSAL"
    assert proposal["commands"][0]["command"] == "update_agent_config"
    assert proposal["manifest"]["nodes"][0]["config"]["max_steps"] == 5


@pytest.mark.asyncio
async def test_agent_advisor_turns_business_answers_into_guarded_commands() -> None:
    handlers = create_handler_registry()
    requirement = _requirement(
        goal="动态选择 MRONJ 原子能力完成风险评估",
        output_name="risk_assessment",
    )
    planned = await handlers[BusinessTaskType.PLAN_SOLUTION].execute(
        AlgorithmExecutionContext("plan", "trace"),
        PlanSolutionPayload(requirement=requirement, solution_version="1.0.0"),
    )

    goal_result = await handlers[BusinessTaskType.DESIGN_SOLUTION].execute(
        AlgorithmExecutionContext("advisor-goal", "trace"),
        DesignSolutionPayload(
            requirement=requirement,
            requirement_version=1,
            manifest=planned.output["manifest"],
            manifest_revision=1,
            user_message="优先完成患者风险评估，再决定是否生成会诊草稿",
            selected_node_ids=["dynamic_agent"],
            agent_advisor_focus=AgentAdvisorFocus.GOAL,
        ),
    )
    goal_proposal = goal_result.output["proposal"]
    assert goal_proposal["commands"][0]["command"] == "update_agent_config"
    assert goal_proposal["manifest"]["nodes"][0]["config"]["goal"] == (
        "优先完成患者风险评估，再决定是否生成会诊草稿"
    )

    capability_result = await handlers[BusinessTaskType.DESIGN_SOLUTION].execute(
        AlgorithmExecutionContext("advisor-capabilities", "trace"),
        DesignSolutionPayload(
            requirement=requirement,
            requirement_version=1,
            manifest=planned.output["manifest"],
            manifest_revision=1,
            user_message="计算颌骨坏死风险、生成会诊建议",
            selected_node_ids=["dynamic_agent"],
            agent_advisor_focus=AgentAdvisorFocus.CAPABILITIES,
        ),
    )
    capability_proposal = capability_result.output["proposal"]
    assert capability_proposal["commands"][0]["command"] == "set_agent_capabilities"
    assert {
        item["id"]
        for item in capability_proposal["manifest"]["nodes"][0]["allowed_capabilities"]
    } == {"mronj.risk-score", "mronj.consultation-generate"}


def test_multi_selection_parallel_instruction_is_a_structured_command() -> None:
    from agent_contracts import SolutionManifest
    from algorithm_core.editing import commands_from_instruction

    manifest = SolutionManifest.model_validate(
        {
            "id": "parallel.demo",
            "version": "1.0.0",
            "name": "Parallel demo",
            "entrypoints": [
                {
                    "name": "main",
                    "input_schema_ref": "inline://input",
                    "output_schema_ref": "inline://output",
                    "start_nodes": ["first"],
                }
            ],
            "nodes": [
                {
                    "id": "first",
                    "capability": planned_ref("mronj.profile-extract"),
                },
                {
                    "id": "second",
                    "capability": planned_ref("structured-data.validate"),
                },
            ],
            "edges": [{"source": "first", "target": "second"}],
        }
    )

    commands = commands_from_instruction(
        manifest,
        "让这两个 Agent 并行执行",
        selected_node_ids=["first", "second"],
    )

    assert commands[0].command == "create_parallel_group"
    assert commands[0].node_ids == ["first", "second"]


def planned_ref(capability_id: str) -> dict[str, str]:
    from builtin_capabilities.catalog import builtin_manifests

    capability = next(item for item in builtin_manifests() if item.id == capability_id)
    assert capability.content_sha256 is not None
    return {
        "id": capability.id,
        "version": capability.version,
        "content_sha256": capability.content_sha256,
    }
