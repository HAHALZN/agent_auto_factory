from agent_contracts import (
    CapabilityKind,
    CapabilityManifest,
    CapabilityStatus,
    ConversationIntent,
    GeneralQuestionKind,
)
from builder_api.conversation import route_conversation


def _capability() -> CapabilityManifest:
    return CapabilityManifest(
        id="paper.synthesize",
        version="1.0.0",
        owner="algorithm",
        kind=CapabilityKind.TASK,
        status=CapabilityStatus.STABLE,
        display_name="生成论文分析报告",
        description="根据已有的证据和知识生成论文分析报告。",
        tags=["论文", "分析"],
        business_examples=["生成结构化论文分析报告"],
        input_schema={"type": "object"},
        output_schema={"type": "object"},
        executor_ref="paper.synthesize",
    )


def test_greeting_is_answered_without_workflow_task() -> None:
    result = route_conversation(
        "你好",
        has_active_design=False,
        selected_node_ids=[],
        capabilities=[_capability()],
    )

    assert result.intent is ConversationIntent.GENERAL_QA
    assert result.question_kind is GeneralQuestionKind.GREETING
    assert "你好" in result.reply
    assert result.suggested_actions


def test_help_and_workflow_examples_have_specific_answers() -> None:
    examples = route_conversation(
        "有哪些业务流程？",
        has_active_design=False,
        selected_node_ids=[],
    )
    help_answer = route_conversation(
        "怎么使用？",
        has_active_design=False,
        selected_node_ids=[],
    )

    assert examples.question_kind is GeneralQuestionKind.WORKFLOW_EXAMPLES
    assert "任何可描述清楚的业务场景" in examples.reply
    assert help_answer.question_kind is GeneralQuestionKind.USAGE_HELP
    assert "候选流程图" in help_answer.reply


def test_ambiguous_question_is_clarified_with_current_context() -> None:
    result = route_conversation(
        "帮我处理一下",
        has_active_design=True,
        has_pending_proposal=True,
        selected_node_ids=[],
    )

    assert result.question_kind is GeneralQuestionKind.CLARIFY
    assert "需要处理什么输入" in result.reply
    assert result.context_hint == "当前状态：存在待确认的候选修改；应用或放弃后再继续调整。"


def test_capability_question_returns_catalog_backed_card_data() -> None:
    result = route_conversation(
        "生成论文分析报告这个原子能力做什么？",
        has_active_design=False,
        selected_node_ids=[],
        capabilities=[_capability()],
    )

    assert result.intent is ConversationIntent.CAPABILITY_QA
    assert [item.id for item in result.capabilities] == ["paper.synthesize"]


def test_only_explicit_goal_starts_workflow_build() -> None:
    general = route_conversation(
        "我想了解论文分析",
        has_active_design=False,
        selected_node_ids=[],
    )
    build = route_conversation(
        "构建一个论文分析流程",
        has_active_design=False,
        selected_node_ids=[],
    )

    assert general.intent is ConversationIntent.GENERAL_QA
    assert build.intent is ConversationIntent.WORKFLOW_BUILD


def test_selected_canvas_edit_is_routed_to_design_task() -> None:
    result = route_conversation(
        "删除这个节点",
        has_active_design=True,
        selected_node_ids=["paper_08_graph_build"],
    )

    assert result.intent is ConversationIntent.WORKFLOW_EDIT
