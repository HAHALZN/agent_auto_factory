import pytest
from agent_contracts import (
    AgentSessionDecisionRequest,
    AgentSessionPhase,
    AgentSessionView,
    CapabilityPlanningSpec,
    CapabilityRiskProfile,
    CapabilitySpec,
    RequirementContextRevision,
    RequirementFact,
    RequirementFactSource,
    RequirementFactStatus,
    SkillSpec,
    TurnIntentDecision,
    TurnIntentType,
    WorkflowEdge,
    WorkflowEntrypoint,
    WorkflowGraph,
    WorkflowNode,
    WorkflowNodeKind,
    WorkflowNodeRef,
    WorkflowTemplateSpec,
)
from algorithm_core.v2_catalog import CapabilityCatalogProjection
from algorithm_core.v2_ledger import RequirementLedger
from algorithm_core.v2_orchestrator import (
    AgentCreationOrchestrator,
    DeterministicRequirementExtractor,
)
from algorithm_core.v2_planning import GraphPlanner
from algorithm_core.v2_risk import RiskEvaluator


class FollowupIntentRouter:
    def __init__(self, followup: TurnIntentType) -> None:
        self.followup = followup

    async def classify(
        self,
        *,
        message: str,
        session: AgentSessionView | None,
        intent_hint: TurnIntentType | None = None,
    ) -> TurnIntentDecision:
        del message
        intent = intent_hint or (
            TurnIntentType.CREATE_AGENT if session is None else self.followup
        )
        mutates = intent in {TurnIntentType.CREATE_AGENT, TurnIntentType.MODIFY_AGENT}
        return TurnIntentDecision(
            type=intent,
            confidence=1,
            source="session_context",
            should_plan=mutates,
            should_mutate_requirement=mutates,
        )


@pytest.mark.asyncio
async def test_deterministic_extractor_preserves_explicit_business_steps() -> None:
    extraction = await DeterministicRequirementExtractor().extract(
        message="你好，我想创建一个论文分析的流程，包括论文爬取，论文理解，论文存储",
        context=None,
    )

    facts = {fact.key: fact.value for fact in extraction.facts}
    assert facts["goal.steps"] == ["论文爬取", "论文理解", "论文存储"]
    assert facts["goal.business_outcome"] == "论文分析的流程"


@pytest.mark.asyncio
async def test_deterministic_extractor_does_not_infer_implicit_steps() -> None:
    extraction = await DeterministicRequirementExtractor().extract(
        message="创建一个论文分析流程",
        context=None,
    )

    assert all(fact.key != "goal.steps" for fact in extraction.facts)


def capability(*, approval: bool = False) -> CapabilitySpec:
    return CapabilitySpec(
        id="document.analyze",
        version="1.0.0",
        status="stable",
        input_schema={"type": "object", "properties": {}},
        output_schema={
            "type": "object",
            "properties": {"result": {}},
            "required": ["result"],
        },
        provides=["result"],
        planning=CapabilityPlanningSpec(
            intents=["分析文档并生成结果"],
            stage="analysis",
        ),
        risk=CapabilityRiskProfile(
            side_effect="write" if approval else "read",
            approval_required=approval,
            reliability=0.95,
        ),
        package_id="builtin.document.analyze",
    )


@pytest.mark.asyncio
async def test_v2_orchestrator_creates_solution_then_draft() -> None:
    planner = GraphPlanner(CapabilityCatalogProjection([capability()]))
    orchestrator = AgentCreationOrchestrator(planner)

    session = await orchestrator.create(
        session_id="session-1",
        workspace_id="workspace-1",
        message="分析文档并生成结果",
        message_id="message-1",
        permissions=frozenset(),
    )

    assert session.phase is AgentSessionPhase.SOLUTION_REVIEW
    assert session.solution is not None
    assert session.solution.plan_review is not None
    assert session.solution.plan_review.confirmable
    assert session.solution.plan_review.items[0].title == "分析文档并生成结果"
    confirmed = await orchestrator.confirm_solution(
        session,
        solution_id=session.solution.id,
        requirement_revision=session.requirement_context.revision,
        permissions=frozenset(),
    )
    assert confirmed.phase is AgentSessionPhase.TESTING
    assert confirmed.draft is not None
    assert [node.id for node in confirmed.draft.graph.nodes] == [
        "start",
        "stage_1_business-step-1",
        "end",
    ]


@pytest.mark.asyncio
async def test_informational_turn_does_not_mutate_requirement_or_draft() -> None:
    orchestrator = AgentCreationOrchestrator(
        GraphPlanner(CapabilityCatalogProjection([capability()])),
        intent_router=FollowupIntentRouter(TurnIntentType.ASK_ABOUT_PLAN),
    )
    session = await orchestrator.create(
        session_id="session-explain",
        workspace_id="workspace-1",
        message="分析文档并生成结果",
        message_id="message-1",
        permissions=frozenset(),
    )
    confirmed = await orchestrator.confirm_solution(
        session,
        solution_id=session.solution.id,
        requirement_revision=session.requirement_context.revision,
        permissions=frozenset(),
    )

    explained = await orchestrator.turn(
        confirmed,
        message="为什么需要这个节点？",
        message_id="message-2",
        permissions=frozenset(),
    )

    assert explained.phase is AgentSessionPhase.TESTING
    assert explained.requirement_context == confirmed.requirement_context
    assert explained.draft == confirmed.draft
    assert explained.last_intent is not None
    assert explained.last_intent.type is TurnIntentType.ASK_ABOUT_PLAN
    assert "本轮仅解释方案" in explained.messages[-1].content


@pytest.mark.asyncio
async def test_workflow_exploration_guides_creation_without_mutating_state() -> None:
    orchestrator = AgentCreationOrchestrator(
        GraphPlanner(CapabilityCatalogProjection([capability()])),
        intent_router=FollowupIntentRouter(TurnIntentType.EXPLORE_WORKFLOW),
    )
    session = await orchestrator.create(
        session_id="session-explore",
        workspace_id="workspace-1",
        message="分析文档并生成结果",
        message_id="message-1",
        permissions=frozenset(),
    )

    explored = await orchestrator.turn(
        session,
        message="论文分析一般有哪些步骤？",
        message_id="message-2",
        permissions=frozenset(),
    )

    assert explored.phase is session.phase
    assert explored.requirement_context == session.requirement_context
    assert explored.solution == session.solution
    assert explored.last_intent is not None
    assert explored.last_intent.type is TurnIntentType.EXPLORE_WORKFLOW
    assert "按这个方案创建 Agent" in explored.messages[-1].content


@pytest.mark.asyncio
async def test_modification_after_draft_creates_new_review_revision() -> None:
    orchestrator = AgentCreationOrchestrator(
        GraphPlanner(CapabilityCatalogProjection([capability()])),
        intent_router=FollowupIntentRouter(TurnIntentType.MODIFY_AGENT),
    )
    session = await orchestrator.create(
        session_id="session-revise",
        workspace_id="workspace-1",
        message="分析文档并生成结果",
        message_id="message-1",
        permissions=frozenset(),
    )
    confirmed = await orchestrator.confirm_solution(
        session,
        solution_id=session.solution.id,
        requirement_revision=session.requirement_context.revision,
        permissions=frozenset(),
    )

    revised = await orchestrator.turn(
        confirmed,
        message="给流程增加一个结果校验步骤",
        message_id="message-2",
        permissions=frozenset(),
    )

    assert revised.phase is AgentSessionPhase.SOLUTION_REVIEW
    assert revised.requirement_context.revision == confirmed.requirement_context.revision + 1
    assert revised.draft is None
    assert revised.solution is not None
    assert revised.solution.status == "READY"
    assert any(event["type"] == "workflow.draft.superseded" for event in revised.events)


@pytest.mark.asyncio
async def test_deterministic_extractor_removes_conversational_goal_wrappers() -> None:
    orchestrator = AgentCreationOrchestrator(GraphPlanner(CapabilityCatalogProjection([])))

    session = await orchestrator.create(
        session_id="session-normalized-goal",
        workspace_id="workspace-1",
        message="我只想实现论文的下载功能",
        message_id="message-1",
        permissions=frozenset(),
    )

    assert session.solution is not None
    assert session.solution.goal == "论文下载"


@pytest.mark.asyncio
async def test_candidate_risk_is_confirmed_only_after_the_capability_enters_the_draft() -> None:
    planner = GraphPlanner(CapabilityCatalogProjection([capability(approval=True)]))
    orchestrator = AgentCreationOrchestrator(planner)

    session = await orchestrator.create(
        session_id="session-risk-gate",
        workspace_id="workspace-1",
        message="分析文档并写入结果",
        message_id="message-1",
        permissions=frozenset(),
    )

    assert session.phase is AgentSessionPhase.SOLUTION_REVIEW
    assert session.pending_decision is None
    assert session.solution is not None

    building = await orchestrator.confirm_solution(
        session,
        solution_id=session.solution.id,
        requirement_revision=session.requirement_context.revision,
        permissions=frozenset(),
    )

    assert building.phase is AgentSessionPhase.TESTING
    assert building.pending_decision is None
    assert building.draft is not None
    assert building.draft.graph.metadata["provider_catalog_used_for_topology"] is False
    assert building.solution is not None
    assert building.solution.status == "CONFIRMED"


@pytest.mark.asyncio
async def test_released_session_cannot_be_mutated_by_a_new_turn() -> None:
    orchestrator = AgentCreationOrchestrator(
        GraphPlanner(CapabilityCatalogProjection([capability()]))
    )
    session = await orchestrator.create(
        session_id="session-immutable",
        workspace_id="workspace-1",
        message="分析文档并生成结果",
        message_id="message-1",
        permissions=frozenset(),
    )
    released = session.model_copy(update={"phase": AgentSessionPhase.RELEASED})

    with pytest.raises(ValueError, match="not allowed in phase RELEASED"):
        await orchestrator.turn(
            released,
            message="覆盖之前的流程",
            message_id="message-2",
            permissions=frozenset(),
            intent_hint=TurnIntentType.MODIFY_AGENT,
        )


def test_v2_risk_requires_confirmation_for_write_capability() -> None:
    context = RequirementContextRevision(
        session_id="session-1",
        revision=1,
        facts=[
            RequirementFact(
                id="goal-1",
                key="goal.business_outcome",
                namespace="goal",
                value="写入分析结果",
                value_type="string",
                status=RequirementFactStatus.CONFIRMED,
                source=RequirementFactSource(type="user", message_id="message-1"),
                revision=1,
            )
        ],
    )

    decision = RiskEvaluator().evaluate(
        capability(approval=True),
        context=context,
        permissions=frozenset(),
    )

    assert decision.decision == "requires_confirmation"
    assert decision.level in {"high", "critical"}

    approved_context = context.model_copy(
        update={
            "revision": 2,
            "facts": [
                *context.facts,
                RequirementFact(
                    id="approval-1",
                    key="authorization.approval_document_analyze",
                    namespace="authorization",
                    value=True,
                    value_type="boolean",
                    status=RequirementFactStatus.CONFIRMED,
                    source=RequirementFactSource(type="user", message_id="message-2"),
                    revision=2,
                ),
            ],
        }
    )
    approved = RiskEvaluator().evaluate(
        capability(approval=True),
        context=approved_context,
        permissions=frozenset(),
    )
    assert approved.decision == "allowed"


def test_proposed_fact_does_not_supersede_confirmed_user_fact() -> None:
    context = RequirementContextRevision(
        session_id="session-1",
        revision=1,
        facts=[
            RequirementFact(
                id="confirmed-output",
                key="output.format",
                namespace="output",
                value="markdown",
                value_type="enum",
                status=RequirementFactStatus.CONFIRMED,
                source=RequirementFactSource(type="user", message_id="message-1"),
                revision=1,
            )
        ],
    )
    proposed = RequirementFact(
        id="proposed-output",
        key="output.format",
        namespace="output",
        value="pdf",
        value_type="enum",
        status=RequirementFactStatus.PROPOSED,
        source=RequirementFactSource(type="model"),
        revision=2,
    )

    updated = RequirementLedger().merge(context, [proposed])

    assert updated.active_facts()["output.format"].value == "markdown"
    assert updated.facts[-1].status is RequirementFactStatus.PROPOSED


@pytest.mark.asyncio
async def test_orchestrator_rejects_unknown_decision() -> None:
    planner = GraphPlanner(CapabilityCatalogProjection([]))
    orchestrator = AgentCreationOrchestrator(planner)
    session = await orchestrator.create(
        session_id="session-2",
        workspace_id="workspace-1",
        message="创建一个 Agent",
        message_id="message-1",
        permissions=frozenset(),
    )

    with pytest.raises(ValueError, match=r"not allowed|missing or stale"):
        await orchestrator.decide(
            session,
            AgentSessionDecisionRequest(
                decision_id="invented",
                fact_key="output.fields",
                value=["result"],
                value_type="string_list",
            ),
            message_id="message-2",
            permissions=frozenset(),
        )


@pytest.mark.asyncio
async def test_v2_planner_can_select_a_skill() -> None:
    skill = SkillSpec(
        id="document.review-skill",
        version="1.0.0",
        status="stable",
        input_schema={"type": "object", "properties": {}},
        output_schema={
            "type": "object",
            "properties": {"result": {}},
            "required": ["result"],
        },
        planning=CapabilityPlanningSpec(
            intents=["审查文档并生成结果"],
            stage="review",
        ),
        risk=CapabilityRiskProfile(side_effect="read", reliability=0.9),
        execution_mode="fixed_graph",
    )
    planner = GraphPlanner(CapabilityCatalogProjection([], skills=[skill]))
    orchestrator = AgentCreationOrchestrator(planner)
    session = await orchestrator.create(
        session_id="session-skill",
        workspace_id="workspace-1",
        message="审查文档并生成结果",
        message_id="message-1",
        permissions=frozenset(),
    )
    assert session.solution is not None

    confirmed = await orchestrator.confirm_solution(
        session,
        solution_id=session.solution.id,
        requirement_revision=session.requirement_context.revision,
        permissions=frozenset(),
    )

    assert confirmed.draft is not None
    assert confirmed.draft.graph.schema_version == "workflow.graph.v4"
    assert confirmed.draft.graph.nodes[1].kind == "BUSINESS_STAGE"
    assert "design_provider_hint" not in confirmed.draft.graph.nodes[1].metadata


@pytest.mark.asyncio
async def test_v2_planner_reuses_a_verified_workflow_template() -> None:
    atomic = capability()
    template = WorkflowTemplateSpec(
        id="document-analysis-template",
        version="1.0.0",
        status="stable",
        goal_patterns=["分析文档并生成结果"],
        graph=WorkflowGraph(
            id="document-analysis-template-graph",
            name="分析文档并生成结果",
            entrypoints=[WorkflowEntrypoint(id="main", start_node="start")],
            nodes=[
                WorkflowNode(id="start", kind=WorkflowNodeKind.START),
                WorkflowNode(
                    id="analyze",
                    kind=WorkflowNodeKind.CAPABILITY,
                    ref=WorkflowNodeRef(id=atomic.id, version=atomic.version),
                    output_schema=atomic.output_schema,
                ),
                WorkflowNode(id="end", kind=WorkflowNodeKind.END),
            ],
            edges=[
                WorkflowEdge(id="start_analyze", source="start", target="analyze"),
                WorkflowEdge(id="analyze_end", source="analyze", target="end"),
            ],
        ),
        reliability=0.99,
    )
    planner = GraphPlanner(CapabilityCatalogProjection([atomic], templates=[template]))
    orchestrator = AgentCreationOrchestrator(planner)
    session = await orchestrator.create(
        session_id="session-template",
        workspace_id="workspace-1",
        message="分析文档并生成结果",
        message_id="message-1",
        permissions=frozenset(),
    )
    assert session.solution is not None

    confirmed = await orchestrator.confirm_solution(
        session,
        solution_id=session.solution.id,
        requirement_revision=session.requirement_context.revision,
        permissions=frozenset(),
    )

    assert confirmed.draft is not None
    assert confirmed.draft.graph.schema_version == "workflow.graph.v4"
    assert "source_template" not in confirmed.draft.graph.metadata
    assert confirmed.draft.graph.nodes[1].kind == "BUSINESS_STAGE"
