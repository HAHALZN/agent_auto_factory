from __future__ import annotations

import pytest
from agent_contracts import (
    CapabilityPlanningSpec,
    CapabilityRiskProfile,
    CapabilitySpec,
    RequirementContextRevision,
    RequirementFact,
    RequirementFactSource,
    RequirementFactStatus,
)
from algorithm_core.v2_catalog import CapabilityCatalogProjection
from algorithm_core.v2_planning import CandidateRetriever, GoalCompiler, GraphPlanner


def _fact(key: str, value: object, value_type: str = "string") -> RequirementFact:
    return RequirementFact.model_validate(
        {
            "id": f"fact:{key}",
            "key": key,
            "namespace": key.split(".", 1)[0],
            "value": value,
            "value_type": value_type,
            "status": RequirementFactStatus.CONFIRMED,
            "source": RequirementFactSource(type="user", message_id="message-1"),
            "revision": 1,
        }
    )


def _capability(
    capability_id: str,
    *,
    requires: list[str] | None = None,
    provides: list[str] | None = None,
    approval_required: bool = False,
    estimated_cost: float = 0,
    estimated_latency_seconds: float = 0,
) -> CapabilitySpec:
    required = requires or []
    output = provides or []
    return CapabilitySpec(
        id=capability_id,
        version="1.0.0",
        status="stable",
        input_schema={
            "type": "object",
            "properties": {name: {} for name in required},
            "required": required,
        },
        output_schema={
            "type": "object",
            "properties": {name: {} for name in output},
            "required": output,
        },
        requires=required,
        provides=output,
        planning=CapabilityPlanningSpec(intents=[capability_id]),
        risk=CapabilityRiskProfile(
            side_effect="write" if approval_required else "read",
            approval_required=approval_required,
            reliability=0.95,
            estimated_cost=estimated_cost,
            estimated_latency_seconds=estimated_latency_seconds,
        ),
        package_id="test.package",
        runtime_entrypoint=capability_id,
    )


class _ScenarioAwareCatalog(CapabilityCatalogProjection):
    def __init__(self, capabilities: list[CapabilitySpec]) -> None:
        super().__init__(capabilities)
        self.requested_scenario: str | None = None

    async def quality_scores(
        self,
        *,
        workspace_id: str,
        subject_ids: list[str],
        scenario_id: str = "global",
    ) -> dict[str, float]:
        del workspace_id, subject_ids
        self.requested_scenario = scenario_id
        return {}


def test_goal_compiler_preserves_explicit_business_step_dependencies() -> None:
    context = RequirementContextRevision(
        session_id="session-1",
        revision=1,
        facts=[
            _fact("goal.business_outcome", "生成可追溯报告"),
            _fact("goal.steps", ["检索资料", "核对证据", "生成报告"], "string_list"),
            _fact("output.fields", ["report"], "string_list"),
        ],
    )

    goal = GoalCompiler().compile(context)

    assert [node.description for node in goal.nodes] == ["检索资料", "核对证据", "生成报告"]
    assert goal.nodes[1].depends_on == ("goal_1",)
    assert goal.nodes[-1].required_outputs == frozenset({"report"})


def test_goal_compiler_supports_explicit_parallel_dependencies() -> None:
    context = RequirementContextRevision(
        session_id="session-1",
        revision=1,
        facts=[
            _fact("goal.business_outcome", "综合评估"),
            _fact(
                "goal.steps",
                [
                    {"id": "collect", "description": "收集数据"},
                    {"id": "risk", "description": "风险分析", "depends_on": ["collect"]},
                    {"id": "quality", "description": "质量核对", "depends_on": ["collect"]},
                    {
                        "id": "report",
                        "description": "生成报告",
                        "depends_on": ["risk", "quality"],
                    },
                ],
                "object",
            ),
            _fact("output.fields", ["report"], "string_list"),
        ],
    )

    goal = GoalCompiler().compile(context)

    assert goal.nodes[1].depends_on == ("collect",)
    assert goal.nodes[2].depends_on == ("collect",)
    assert goal.nodes[3].depends_on == ("risk", "quality")


@pytest.mark.asyncio
async def test_retrieval_applies_budget_and_latency_as_hard_constraints() -> None:
    cheap = _capability(
        "report.cheap",
        provides=["report"],
        estimated_cost=1,
        estimated_latency_seconds=5,
    )
    expensive = _capability(
        "report.expensive",
        provides=["report"],
        estimated_cost=20,
        estimated_latency_seconds=120,
    )
    context = RequirementContextRevision(
        session_id="session-1",
        revision=1,
        facts=[
            _fact("goal.business_outcome", "generate report"),
            _fact("output.fields", ["report"], "string_list"),
            _fact("budget.max_cost", 5, "number"),
            _fact("runtime.max_latency_seconds", 30, "duration"),
        ],
    )

    candidates = await CandidateRetriever(CapabilityCatalogProjection([expensive, cheap])).retrieve(
        goal=GoalCompiler().compile(context),
        context=context,
        workspace_id="workspace-1",
        permissions=frozenset(),
    )

    assert [item.capability.id for item in candidates] == [cheap.id]


@pytest.mark.asyncio
async def test_beam_search_compiles_capabilities_into_business_stages() -> None:
    fetch = _capability("source.fetch", provides=["document"])
    publish = _capability(
        "report.publish",
        requires=["document"],
        provides=["report"],
        approval_required=True,
    )
    context = RequirementContextRevision(
        session_id="session-1",
        revision=1,
        facts=[
            _fact("goal.business_outcome", "fetch source and publish report"),
            _fact("output.fields", ["report"], "string_list"),
            _fact("authorization.approval_report_publish", True, "boolean"),
        ],
    )
    draft = await GraphPlanner(CapabilityCatalogProjection([publish, fetch])).plan(
        session_id="session-1",
        workspace_id="workspace-1",
        context=context,
        permissions=frozenset(),
    )

    assert [node.kind for node in draft.graph.nodes] == ["START", "BUSINESS_STAGE", "END"]
    assert draft.graph.schema_version == "workflow.graph.v4"
    assert draft.graph.nodes[1].stage is not None
    assert draft.graph.nodes[1].stage.execution_policy.mode.value == (
        "AUTO_WITH_HUMAN_FALLBACK"
    )
    assert draft.graph.nodes[1].stage.execution_policy.max_automation_attempts == 3
    assert draft.graph.metadata["provider_catalog_used_for_topology"] is False
    assert not draft.capability_refs
    assert not draft.validation_errors


@pytest.mark.asyncio
async def test_low_reliability_provider_keeps_human_fallback() -> None:
    capability = _capability("report.generate", provides=["report"])
    capability.risk.reliability = 0.6
    context = RequirementContextRevision(
        session_id="session-low-reliability",
        revision=1,
        facts=[
            _fact("goal.business_outcome", "generate report"),
            _fact("output.fields", ["report"], "string_list"),
        ],
    )

    draft = await GraphPlanner(CapabilityCatalogProjection([capability])).plan(
        session_id=context.session_id,
        workspace_id="workspace-1",
        context=context,
        permissions=frozenset(),
    )

    assert draft.graph.nodes[1].stage is not None
    assert (
        draft.graph.nodes[1].stage.execution_policy.mode.value
        == "AUTO_WITH_HUMAN_FALLBACK"
    )


@pytest.mark.asyncio
async def test_plan_preview_blocks_confirmation_before_missing_dependency_is_resolved() -> None:
    publish = _capability(
        "report.publish",
        requires=["document"],
        provides=["report"],
    )
    context = RequirementContextRevision(
        session_id="session-preview",
        revision=1,
        facts=[
            _fact("goal.business_outcome", "生成报告"),
            _fact("output.fields", ["report"], "string_list"),
        ],
    )
    planner = GraphPlanner(CapabilityCatalogProjection([publish]))

    review = await planner.preview(
        workspace_id="workspace-1",
        context=context,
        permissions=frozenset(),
    )

    assert not review.confirmable
    assert review.pending_decision is not None
    assert review.pending_decision.fact_key == "input.document"
    assert review.pending_decision.input_placeholder == "请输入document"
    assert review.items[0].status.value == "needs_input"
    draft = await planner.plan(
        session_id="session-preview",
        workspace_id="workspace-1",
        context=context,
        permissions=frozenset(),
    )
    assert draft.graph.schema_version == "workflow.graph.v4"
    assert draft.graph.nodes[1].kind == "BUSINESS_STAGE"
    assert draft.graph.nodes[1].stage is not None
    assert draft.graph.nodes[1].stage.execution_policy.mode.value == (
        "AUTO_WITH_HUMAN_FALLBACK"
    )


@pytest.mark.asyncio
async def test_plan_preview_resolves_generated_analysis_instead_of_asking_user_for_it() -> None:
    analyze = _capability(
        "paper.analyze",
        requires=["artifact_payload"],
        provides=["structured_paper_analysis"],
    )
    retrieve = _capability(
        "literature.evidence-retrieve",
        requires=["structured_paper_analysis", "literature_question"],
        provides=["literature_evidence_context"],
    )
    analyze = analyze.model_copy(
        update={
            "input_schema": {
                "type": "object",
                "properties": {
                    "artifact_payload": {
                        "type": "object",
                        "x-input-role": "runtime_file",
                        "x-widget": "file_upload",
                    }
                },
                "required": ["artifact_payload"],
            }
        }
    )
    retrieve = retrieve.model_copy(
        update={
            "input_schema": {
                "type": "object",
                "properties": {
                    "structured_paper_analysis": {"x-input-role": "upstream"},
                    "literature_question": {
                        "type": "string",
                        "x-input-role": "runtime_business",
                    },
                },
                "required": ["structured_paper_analysis", "literature_question"],
            }
        }
    )
    context = RequirementContextRevision(
        session_id="session-generated-analysis",
        revision=1,
        facts=[
            _fact("goal.business_outcome", "依据论文回答研究问题"),
            _fact("output.fields", ["literature_evidence_context"], "string_list"),
        ],
    )

    review = await GraphPlanner(
        CapabilityCatalogProjection([retrieve, analyze])
    ).preview(
        workspace_id="workspace-1",
        context=context,
        permissions=frozenset(),
    )

    assert review.pending_decision is None
    assert review.confirmable
    assert {item.selected_capability.id for item in review.items} == {
        "paper.analyze",
        "literature.evidence-retrieve",
    }


@pytest.mark.asyncio
async def test_plan_preview_localizes_fields_and_excludes_internal_output_suggestions() -> None:
    analysis = _capability(
        "paper.analysis",
        requires=["document_content"],
        provides=["structured_paper_analysis"],
    ).model_copy(
        update={
            "input_schema": {
                "type": "object",
                "properties": {
                    "document_content": {"title": "文档内容", "description": "论文正文"}
                },
                "required": ["document_content"],
            },
            "output_schema": {
                "type": "object",
                "properties": {
                    "structured_paper_analysis": {
                        "title": "结构化论文分析报告",
                        "description": "包含研究方法、主要结果和证据。",
                        "x-output-role": "deliverable",
                    }
                },
                "required": ["structured_paper_analysis"],
            },
        }
    )
    internal = _capability(
        "paper.internal",
        requires=["document_content"],
        provides=["artifact_payload"],
    ).model_copy(
        update={
            "output_schema": {
                "type": "object",
                "properties": {
                    "artifact_payload": {
                        "title": "内部文件内容",
                        "x-output-role": "intermediate",
                    }
                },
                "required": ["artifact_payload"],
            }
        }
    )
    context = RequirementContextRevision(
        session_id="session-localized-fields",
        revision=1,
        facts=[_fact("goal.business_outcome", "构建论文分析 Agent")],
    )

    review = await GraphPlanner(CapabilityCatalogProjection([analysis, internal])).preview(
        workspace_id="workspace-1",
        context=context,
        permissions=frozenset(),
    )

    assert review.pending_decision is not None
    assert review.pending_decision.suggested_answers == [["structured_paper_analysis"]]
    assert review.pending_decision.suggested_options[0].label == "结构化论文分析报告"
    assert review.items[0].input_fields[0].label == "文档内容"
    assert review.items[0].output_fields[0].label in {
        "结构化论文分析报告",
        "内部文件内容",
    }
    assert "缺少输入：文档内容" in {
        item.blocking_reason for item in review.items if item.blocking_reason
    }


@pytest.mark.asyncio
async def test_feedback_quality_changes_deterministic_candidate_ranking() -> None:
    first = _capability("report.first", provides=["report"])
    second = _capability("report.second", provides=["report"])
    context = RequirementContextRevision(
        session_id="session-1",
        revision=1,
        facts=[
            _fact("goal.business_outcome", "generate report"),
            _fact("output.fields", ["report"], "string_list"),
        ],
    )
    catalog = CapabilityCatalogProjection(
        [first, second],
        quality={first.id: 0.1, second.id: 0.95},
    )

    candidates = await CandidateRetriever(catalog).retrieve(
        goal=GoalCompiler().compile(context),
        context=context,
        workspace_id="workspace-1",
        permissions=frozenset(),
    )

    assert [item.capability.id for item in candidates[:2]] == [second.id, first.id]


@pytest.mark.asyncio
async def test_zero_output_capability_is_not_a_planning_candidate() -> None:
    control_strategy = _capability("internal.control-strategy")
    context = RequirementContextRevision(
        session_id="session-dynamic",
        revision=1,
        facts=[_fact("goal.business_outcome", "创建一个论文分析 Agent")],
    )
    planner = GraphPlanner(CapabilityCatalogProjection([control_strategy]))

    review = await planner.preview(
        workspace_id="workspace-1",
        context=context,
        permissions=frozenset(),
    )

    assert not review.confirmable
    assert not review.items
    assert review.pending_decision is not None
    assert review.pending_decision.fact_key == "output.fields"


@pytest.mark.asyncio
async def test_candidate_retrieval_passes_requirement_scenario_to_quality_lookup() -> None:
    capability = _capability("paper.download", provides=["paper_file"])
    context = RequirementContextRevision(
        session_id="session-scenario",
        revision=1,
        facts=[
            _fact("goal.business_outcome", "download paper"),
            _fact("output.fields", ["paper_file"], "string_list"),
            _fact("scenario.id", "literature-download"),
        ],
    )
    catalog = _ScenarioAwareCatalog([capability])

    await CandidateRetriever(catalog).retrieve(
        goal=GoalCompiler().compile(context),
        context=context,
        workspace_id="workspace-1",
        permissions=frozenset(),
    )

    assert catalog.requested_scenario == "literature-download"


@pytest.mark.asyncio
async def test_graph_planner_preserves_parallel_dependencies_with_an_explicit_join() -> None:
    context = RequirementContextRevision(
        session_id="session-parallel",
        revision=1,
        facts=[
            _fact("goal.business_outcome", "collect risk quality report"),
            _fact(
                "goal.steps",
                [
                    {"id": "collect", "description": "collect"},
                    {"id": "risk", "description": "risk", "depends_on": ["collect"]},
                    {"id": "quality", "description": "quality", "depends_on": ["collect"]},
                    {
                        "id": "report",
                        "description": "report",
                        "depends_on": ["risk", "quality"],
                    },
                ],
                "object",
            ),
            _fact("input.request", "case-1"),
            _fact("output.fields", ["report"], "string_list"),
        ],
    )
    draft = await GraphPlanner(
        CapabilityCatalogProjection(
            [
                _capability("collect", requires=["request"], provides=["shared"]),
                _capability("risk", requires=["shared"], provides=["risk_result"]),
                _capability("quality", requires=["shared"], provides=["quality_result"]),
                _capability(
                    "report",
                    requires=["risk_result", "quality_result"],
                    provides=["report"],
                ),
            ]
        )
    ).plan(
        session_id="session-parallel",
        workspace_id="workspace-1",
        context=context,
        permissions=frozenset(),
    )

    join = next(node for node in draft.graph.nodes if node.kind == "JOIN")
    incoming = {edge.source for edge in draft.graph.edges if edge.target == join.id}
    outgoing = {edge.target for edge in draft.graph.edges if edge.source == join.id}
    assert incoming == {"stage_2_risk", "stage_3_quality"}
    assert outgoing == {"stage_4_report"}
    assert not draft.validation_errors
