from __future__ import annotations

import pytest
from agent_contracts import (
    BusinessTaskType,
    DesignSolutionPayload,
    PlanSolutionPayload,
    RequirementSpec,
    ReviseSolutionPayload,
)
from algorithm_core import AlgorithmExecutionContext, create_handler_registry
from algorithm_core.errors import CapabilityGapError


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
        "paper.normalize",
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
        "paper.normalize",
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
        "paper.normalize",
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
        "paper.normalize",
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
            selected_node_ids=["paper_01_normalize"],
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


def planned_ref(capability_id: str) -> dict[str, str]:
    from builtin_capabilities.catalog import builtin_manifests

    capability = next(item for item in builtin_manifests() if item.id == capability_id)
    assert capability.content_sha256 is not None
    return {
        "id": capability.id,
        "version": capability.version,
        "content_sha256": capability.content_sha256,
    }
