from __future__ import annotations

from collections.abc import Sequence

import pytest
from agent_contracts import (
    CapabilityKind,
    CapabilityManifest,
    CapabilityStatus,
    DesignSolutionPayload,
    RequirementSpec,
    RunSolutionPayload,
    WorkflowIntent,
)
from agent_contracts.solutions import ConditionExpression, ConditionOperator, ManifestEdge
from algorithm_core import AlgorithmExecutionContext
from algorithm_core.catalog import CapabilityCatalog
from algorithm_core.delivery import DeliveryClosureResolver, RuntimeClassifier
from algorithm_core.design import (
    DesignSolutionGraph,
    detect_clarification_questions,
)
from algorithm_core.handlers import RunSolutionHandler
from algorithm_core.planning import GraphPlanDraft, GraphPlanNode
from builtin_capabilities.executors import ExecutorRegistry


def capability(
    capability_id: str,
    *,
    requires: list[str],
    provides: list[str],
    p95: float = 2,
    scheduling: str = "either",
    dependencies: list[str] | None = None,
    requires_approval: bool = False,
) -> CapabilityManifest:
    return CapabilityManifest(
        id=capability_id,
        version="1.0.0",
        owner="algorithm",
        kind=CapabilityKind.TOOL,
        status=CapabilityStatus.VERIFIED,
        display_name=capability_id,
        description="投诉 complaint workflow capability",
        tags=["投诉", "complaint"],
        input_schema={
            "type": "object",
            "properties": {name: {} for name in requires},
            "required": requires,
        },
        output_schema={
            "type": "object",
            "properties": {name: {} for name in provides},
        },
        requires=requires,
        provides=provides,
        executor_ref=capability_id,
        idempotency="inherent",
        side_effects={
            "mode": "external" if requires_approval else "none",
            "requires_approval": requires_approval,
        },
        dependencies=dependencies or [],
        execution_profile={
            "p50_seconds": p95 / 2,
            "p95_seconds": p95,
            "hard_timeout_seconds": max(60, int(p95)),
            "scheduling": scheduling,
        },
    )


class FakePlanningModel:
    async def normalize(self, requirement: RequirementSpec) -> WorkflowIntent:
        return WorkflowIntent(
            goal=requirement.business_goal,
            required_inputs=["message"],
            required_outputs=["reply"],
            mandatory_steps=["分类", "生成回复"],
        )

    async def plan(
        self,
        intent: WorkflowIntent,
        candidates: Sequence[CapabilityManifest],
        validation_errors: list[str] | None = None,
    ) -> GraphPlanDraft:
        del intent, candidates, validation_errors
        return GraphPlanDraft(
            id="complaint-agent",
            name="投诉处理 Agent",
            nodes=[
                GraphPlanNode(
                    id="classify",
                    capability_id="complaint.classify",
                    capability_version="1.0.0",
                ),
                GraphPlanNode(
                    id="reply",
                    capability_id="complaint.reply",
                    capability_version="1.0.0",
                ),
            ],
            edges=[ManifestEdge(source="classify", target="reply")],
            start_nodes=["classify"],
        )

    async def edit(
        self,
        manifest: object,
        instruction: str,
        selected_node_ids: list[str],
        candidates: Sequence[CapabilityManifest],
        validation_errors: list[str] | None = None,
    ) -> list[object]:
        del manifest, instruction, selected_node_ids, candidates, validation_errors
        return []


class PlanningStageObserver:
    def __init__(self) -> None:
        self.events: list[dict[str, object]] = []

    async def planning_stage(
        self,
        *,
        stage: str,
        status: str,
        summary: str,
        metrics: dict[str, int | float],
    ) -> None:
        self.events.append(
            {
                "stage": stage,
                "status": status,
                "summary": summary,
                "metrics": metrics,
            }
        )


class BranchingPlanningModel(FakePlanningModel):
    async def plan(
        self,
        intent: WorkflowIntent,
        candidates: Sequence[CapabilityManifest],
        validation_errors: list[str] | None = None,
    ) -> GraphPlanDraft:
        del intent, candidates, validation_errors
        return GraphPlanDraft(
            id="complaint-routing-agent",
            name="投诉分流 Agent",
            nodes=[
                GraphPlanNode(
                    id="classify",
                    capability_id="complaint.classify",
                    capability_version="1.0.0",
                ),
                GraphPlanNode(
                    id="approval",
                    capability_id="complaint.approval",
                    capability_version="1.0.0",
                ),
                GraphPlanNode(
                    id="reply",
                    capability_id="complaint.reply",
                    capability_version="1.0.0",
                ),
            ],
            edges=[
                ManifestEdge(
                    source="classify",
                    target="approval",
                    condition=ConditionExpression(
                        operator=ConditionOperator.GTE,
                        path="risk_score",
                        value=80,
                    ),
                ),
                ManifestEdge(
                    source="classify",
                    target="reply",
                    condition=ConditionExpression(operator=ConditionOperator.ALWAYS),
                ),
                ManifestEdge(source="approval", target="reply"),
            ],
            start_nodes=["classify"],
        )


def requirement() -> RequirementSpec:
    return RequirementSpec(
        business_goal="读取投诉、分类并生成回复草稿",
        audience_roles=["业务人员"],
        input_schema={
            "type": "object",
            "properties": {"message": {"type": "string"}},
            "required": ["message"],
        },
        output_schema={
            "type": "object",
            "properties": {"reply": {"type": "string"}},
            "required": ["reply"],
        },
    )


@pytest.mark.asyncio
async def test_design_graph_creates_bootstrap_proposal_without_confirming_inference() -> None:
    catalog = CapabilityCatalog(
        [
            capability("complaint.classify", requires=["message"], provides=["category"]),
            capability("complaint.reply", requires=["category"], provides=["reply"]),
        ]
    )
    source = requirement().model_copy(
        update={"inferred_information": {"delivery_channel": "email"}}
    )
    result = await DesignSolutionGraph(
        catalog,
        planning_model=FakePlanningModel(),
    ).execute(
        DesignSolutionPayload(
            requirement=source,
            requirement_version=1,
            manifest_revision=0,
            user_message=source.business_goal,
        )
    )

    assert result.proposal is not None
    assert result.proposal.base_revision == 0
    assert [node.id for node in result.proposal.manifest.nodes] == ["classify", "reply"]
    assert result.requirement.inferred_information == {"delivery_channel": "email"}
    assert result.requirement.confirmed_information["latest_user_statement"] == source.business_goal
    assert result.readiness.ready_for_test is True
    assert result.readiness.ready_for_release is False


@pytest.mark.asyncio
async def test_design_graph_emits_safe_planning_stage_progress() -> None:
    catalog = CapabilityCatalog(
        [
            capability("complaint.classify", requires=["message"], provides=["category"]),
            capability("complaint.reply", requires=["category"], provides=["reply"]),
        ]
    )
    observer = PlanningStageObserver()

    await DesignSolutionGraph(catalog).execute(
        DesignSolutionPayload(
            requirement=requirement(),
            requirement_version=1,
            manifest_revision=0,
            user_message="读取投诉、分类并生成回复草稿",
        ),
        observer=observer,
    )

    assert [(event["stage"], event["status"]) for event in observer.events] == [
        ("requirement_understanding", "running"),
        ("requirement_understanding", "succeeded"),
        ("capability_retrieval", "running"),
        ("capability_retrieval", "succeeded"),
        ("goal_decomposition", "succeeded"),
        ("candidate_synthesis", "running"),
        ("candidate_synthesis", "succeeded"),
        ("graph_validation", "running"),
        ("graph_validation", "succeeded"),
        ("candidate_ready", "waiting_user"),
    ]
    assert all("读取投诉" not in str(event) for event in observer.events)


def test_gap_detector_is_stable_and_limits_are_applied_by_graph() -> None:
    spec = RequirementSpec(
        business_goal="高风险投诉转人工，普通投诉发送回复",
        audience_roles=["业务人员"],
        input_schema={"type": "object", "properties": {"message": {}}},
        output_schema={"type": "object", "properties": {"result": {}}},
        inferred_information={"channel": "email"},
    )
    first = detect_clarification_questions(spec)
    second = detect_clarification_questions(spec)
    assert first == second
    assert [item.id for item in first[:3]] == [
        "risk_threshold",
        "approver",
        "failure_strategy",
    ]


@pytest.mark.asyncio
async def test_runtime_classifier_and_delivery_closure_are_deterministic() -> None:
    classify = capability(
        "complaint.classify",
        requires=["message"],
        provides=["category"],
        p95=2,
    )
    reply = capability(
        "complaint.reply",
        requires=["category"],
        provides=["reply"],
        p95=40,
        scheduling="background",
        dependencies=["complaint.classify@1.0.0"],
    )
    catalog = CapabilityCatalog([classify, reply])
    result = await DesignSolutionGraph(
        catalog,
        planning_model=FakePlanningModel(),
    ).execute(
        DesignSolutionPayload(
            requirement=requirement(),
            requirement_version=1,
            manifest_revision=0,
            user_message=requirement().business_goal,
        )
    )
    assert result.proposal is not None
    manifest = result.proposal.manifest

    plan = RuntimeClassifier(catalog).classify(manifest)
    repeated_plan = RuntimeClassifier(catalog).classify(manifest)
    assert plan == repeated_plan
    assert [segment.target for segment in plan.segments] == [
        "LANGGRAPH",
        "BACKGROUND_TASK",
    ]
    assert plan.critical_path_p95_seconds == 42
    first_lock, first_delivery = DeliveryClosureResolver(catalog).resolve(manifest)
    second_lock, second_delivery = DeliveryClosureResolver(catalog).resolve(manifest)
    assert first_lock == second_lock
    assert first_delivery == second_delivery
    assert first_delivery.delivery_sha256 is not None

    delivered_refs = {
        (item.capability.id, item.capability.version) for item in first_delivery.capabilities
    }
    sealed_catalog = CapabilityCatalog(
        [item for item in catalog.all() if (item.id, item.version) in delivered_refs]
    )
    for locked in first_lock.capabilities:
        resolved = sealed_catalog.require(
            locked.capability.id,
            locked.capability.version,
        )
        assert resolved.executor_ref == locked.executor_ref


@pytest.mark.asyncio
async def test_standard_complaint_routes_normal_high_risk_and_failure_paths() -> None:
    classify = capability(
        "complaint.classify",
        requires=["message"],
        provides=["category", "risk_score"],
    )
    approval = capability(
        "complaint.approval",
        requires=["risk_score"],
        provides=["approval_status"],
        requires_approval=True,
    )
    reply = capability(
        "complaint.reply",
        requires=["category"],
        provides=["result"],
    )
    catalog = CapabilityCatalog([classify, approval, reply])
    result = await DesignSolutionGraph(
        catalog,
        planning_model=BranchingPlanningModel(),
    ).execute(
        DesignSolutionPayload(
            requirement=RequirementSpec(
                business_goal="读取投诉、分类、高风险转人工、普通投诉生成回复草稿",
                audience_roles=["业务人员"],
                input_schema={
                    "type": "object",
                    "properties": {"message": {}},
                    "required": ["message"],
                },
                output_schema={
                    "type": "object",
                    "properties": {"result": {}},
                    "required": ["result"],
                },
                confirmed_information={
                    "risk_threshold": 80,
                    "approver": "业务主管",
                    "failure_strategy": "失败后转人工",
                    "delivery_mode": "只生成草稿",
                },
            ),
            requirement_version=1,
            manifest_revision=0,
            user_message="按已确认规则生成流程",
        )
    )
    assert result.proposal is not None
    manifest = result.proposal.manifest
    approval_node = next(node for node in manifest.nodes if node.id == "approval")
    assert approval_node.approval.required is True
    assert any(
        edge.condition and edge.condition.operator is ConditionOperator.ALWAYS
        for edge in manifest.edges
        if edge.source == "classify"
    )

    executors = ExecutorRegistry()

    async def classify_executor(state: dict[str, object]) -> dict[str, object]:
        score = 90 if "严重" in str(state["message"]) else 20
        return {**state, "category": "complaint", "risk_score": score}

    async def approval_executor(state: dict[str, object]) -> dict[str, object]:
        return {**state, "approval_status": "approved"}

    async def reply_executor(state: dict[str, object]) -> dict[str, object]:
        return {**state, "result": {"draft": "已生成回复草稿"}}

    executors.register("complaint.classify", classify_executor)
    executors.register("complaint.approval", approval_executor)
    executors.register("complaint.reply", reply_executor)
    handler = RunSolutionHandler(executors, catalog=catalog)
    normal = await handler.execute(
        AlgorithmExecutionContext(algorithm_task_id="normal", trace_id="trace"),
        RunSolutionPayload(
            manifest=manifest,
            entrypoint="main",
            input={"message": "普通物流延误"},
        ),
    )
    assert normal.output == {"draft": "已生成回复草稿"}
    high = await handler.execute(
        AlgorithmExecutionContext(
            algorithm_task_id="high",
            trace_id="trace",
            approved_nodes=frozenset({"approval"}),
        ),
        RunSolutionPayload(
            manifest=manifest,
            entrypoint="main",
            input={"message": "严重安全投诉"},
        ),
    )
    assert high.output == {"draft": "已生成回复草稿"}

    async def failing_classifier(_: dict[str, object]) -> dict[str, object]:
        raise RuntimeError("classification unavailable")

    failing_executors = ExecutorRegistry()
    failing_executors.register("complaint.classify", failing_classifier)
    failing_executors.register("complaint.approval", approval_executor)
    failing_executors.register("complaint.reply", reply_executor)
    with pytest.raises(RuntimeError, match="classification unavailable"):
        await RunSolutionHandler(failing_executors, catalog=catalog).execute(
            AlgorithmExecutionContext(algorithm_task_id="failure", trace_id="trace"),
            RunSolutionPayload(
                manifest=manifest,
                entrypoint="main",
                input={"message": "能力失败测试"},
            ),
        )
