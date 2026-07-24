from __future__ import annotations

import re
from collections.abc import Iterable

from agent_contracts import (
    CapabilityManifest,
    ConversationIntent,
    ConversationRouteResponse,
    ConversationSuggestedAction,
    GeneralQuestionKind,
)


def route_conversation(
    message: str,
    *,
    has_active_design: bool,
    selected_node_ids: list[str],
    has_pending_proposal: bool = False,
    capabilities: Iterable[CapabilityManifest] = (),
) -> ConversationRouteResponse:
    """Route conversational input without creating an algorithm task.

    The router intentionally prefers a harmless general answer whenever the
    message is ambiguous.  Creating a workflow is a higher-cost action and is
    only selected for an explicit business goal or a canvas-edit instruction.
    """

    normalized = _normalize(message)
    catalog = list(capabilities)
    if has_active_design and _is_edit_instruction(normalized, selected_node_ids):
        return ConversationRouteResponse(
            intent=ConversationIntent.WORKFLOW_EDIT,
            reply="我会把这条指令作为当前流程的候选修改处理，确认后才会写入版本。",
            suggested_actions=[],
        )

    matches = _capability_matches(normalized, catalog)
    if _is_capability_question(normalized) and matches:
        names = "、".join(item.display_name for item in matches[:3])
        return ConversationRouteResponse(
            intent=ConversationIntent.CAPABILITY_QA,
            reply=(
                f"已找到 {names}。你可以查看它们的业务用途、输入和产出；"
                "只有点击开始构建或明确描述流程目标时，系统才会创建流程任务。"
            ),
            suggested_actions=[
                ConversationSuggestedAction(
                    action="inspect_capability",
                    label="查看原子能力详情",
                    message=matches[0].display_name,
                ),
                ConversationSuggestedAction(
                    action="start_workflow_build",
                    label="以此能力开始构建",
                    message=f"构建一个使用{matches[0].display_name}的业务流程",
                ),
            ],
            capabilities=matches[:5],
        )

    if _is_explicit_workflow_goal(normalized):
        return ConversationRouteResponse(
            intent=ConversationIntent.WORKFLOW_BUILD,
            reply="已识别为业务流程构建需求，正在使用已注册原子能力生成候选流程。",
            suggested_actions=[],
        )

    question_kind = _classify_general_question(normalized)
    reply, actions = _general_answer(question_kind, catalog, has_active_design)
    return ConversationRouteResponse(
        intent=ConversationIntent.GENERAL_QA,
        question_kind=question_kind,
        reply=reply,
        context_hint=_context_hint(
            has_active_design=has_active_design,
            has_pending_proposal=has_pending_proposal,
            selected_node_ids=selected_node_ids,
        ),
        suggested_actions=actions,
    )


def _normalize(message: str) -> str:
    return re.sub(r"\s+", "", message.strip().lower())


def _is_edit_instruction(message: str, selected_node_ids: list[str]) -> bool:
    edit_markers = (
        "删除",
        "移除",
        "替换",
        "修改",
        "调整",
        "设置",
        "允许",
        "禁止",
        "增加",
        "添加",
        "连接",
        "超时",
        "最大步骤",
        "token",
    )
    return bool(selected_node_ids) and any(marker in message for marker in edit_markers)


def _is_capability_question(message: str) -> bool:
    return any(
        marker in message
        for marker in (
            "原子能力",
            "能力",
            "功能",
            "做什么",
            "是什么",
            "输入",
            "输出",
            "用途",
        )
    )


def _is_explicit_workflow_goal(message: str) -> bool:
    return (
        any(
            marker in message
            for marker in (
                "构建",
                "创建",
                "生成流程",
                "设计流程",
                "搭建流程",
                "编排流程",
                "分析论文",
                "处理投诉",
                "风险评估流程",
            )
        )
        or re.search(r"分析.{0,12}论文", message) is not None
        or ("动态选择" in message and ("风险" in message or "原子能力" in message))
    )


def _capability_matches(
    message: str,
    capabilities: list[CapabilityManifest],
) -> list[CapabilityManifest]:
    aliases = {
        "风险评分": "mronj.risk-score",
        "颌骨坏死风险": "mronj.risk-score",
        "会诊建议": "mronj.consultation-generate",
        "论文分析": "paper.synthesize",
        "论文结构": "paper.structure-parse",
        "知识解析": "paper.knowledge-build",
    }
    selected_ids = {
        capability_id
        for alias, capability_id in aliases.items()
        if alias in message
    }
    matches: list[CapabilityManifest] = []
    for capability in capabilities:
        terms = (
            capability.id.lower(),
            capability.display_name.lower(),
            *[tag.lower() for tag in capability.tags],
            *[example.lower() for example in capability.business_examples],
        )
        if capability.id in selected_ids or any(
            term and (term in message or message in term) for term in terms
        ):
            matches.append(capability)
    return matches


def _classify_general_question(message: str) -> GeneralQuestionKind:
    if message in {"你好", "您好", "嗨", "hello", "hi"}:
        return GeneralQuestionKind.GREETING
    if any(marker in message for marker in ("有哪些业务流程", "有哪些流程", "流程示例")):
        return GeneralQuestionKind.WORKFLOW_EXAMPLES
    if any(marker in message for marker in ("怎么使用", "如何使用", "帮助", "怎么构建")):
        return GeneralQuestionKind.USAGE_HELP
    if any(marker in message for marker in ("你能做什么", "能做什么", "平台功能", "平台能做什么")):
        return GeneralQuestionKind.PLATFORM_OVERVIEW
    if any(marker in message for marker in ("天气", "新闻", "股票", "翻译", "写诗")):
        return GeneralQuestionKind.OUT_OF_SCOPE
    if any(marker in message for marker in ("论文", "mronj", "颌骨", "风险评估", "投诉")):
        return GeneralQuestionKind.DOMAIN_EXPLANATION
    return GeneralQuestionKind.CLARIFY


def _general_answer(
    question_kind: GeneralQuestionKind,
    capabilities: list[CapabilityManifest],
    has_active_design: bool,
) -> tuple[str, list[ConversationSuggestedAction]]:
    if question_kind is GeneralQuestionKind.GREETING:
        return (
            (
                "你好。当前已有一个流程草稿，你可以继续修改、解释节点或进行沙箱测试。"
                if has_active_design
                else "你好。你是想构建一个新的业务流程，还是想了解已有原子能力？"
            ),
            _general_actions(),
        )
    if question_kind is GeneralQuestionKind.WORKFLOW_EXAMPLES:
        return (
            "当前可以从三类典型场景开始：论文分析、MRONJ 风险评估和自定义业务自动化。"
            "描述你的业务输入与希望得到的结果后，系统会生成候选流程图供你确认。",
            _general_actions(),
        )
    if question_kind is GeneralQuestionKind.USAGE_HELP:
        return (
            "使用方式很简单：先描述业务目标，再查看候选流程图，确认后才会保存为正式版本。"
            "之后可点击节点，通过对话修改能力、职责或执行预算。",
            _general_actions(),
        )
    if question_kind is GeneralQuestionKind.PLATFORM_OVERVIEW:
        return (
            "我可以协助你完成四件事：用自然语言构建流程、在画布上修改节点、"
            "了解原子能力，以及用沙箱测试流程。流程只会使用已注册的原子能力。",
            _general_actions(),
        )
    if question_kind is GeneralQuestionKind.DOMAIN_EXPLANATION:
        return (
            "这个业务场景可以被编排为可确认的流程。你可以告诉我需要处理什么输入、"
            "希望得到什么结果；也可以直接说“构建一个流程”。",
            _general_actions(),
        )
    if question_kind is GeneralQuestionKind.OUT_OF_SCOPE:
        return (
            "这个平台主要用于构建、修改和测试业务 Agent 流程。"
            "如果你希望自动化某个业务场景，请描述需要处理的输入和预期结果。",
            [],
        )
    names = _business_capability_names(capabilities)
    suffix = f"例如可从{names}开始。" if names else ""
    return (
        "为了帮你生成合适的流程，请告诉我两件事：需要处理什么输入，以及最终希望得到什么结果。"
        + suffix,
        _general_actions(),
    )


def _business_capability_names(capabilities: list[CapabilityManifest]) -> str:
    selected = [
        item
        for item in capabilities
        if item.id.startswith(("paper.", "mronj.", "structured-data.", "response."))
    ]
    return "、".join(_business_name(item) for item in selected[:3])


def _business_name(capability: CapabilityManifest) -> str:
    return {
        "mronj.profile-extract": "患者风险信息提取",
        "mronj.risk-score": "MRONJ 风险评估",
        "mronj.consultation-generate": "会诊建议生成",
        "paper.ingest": "论文接收与整理",
        "paper.synthesize": "论文分析报告生成",
    }.get(capability.id, capability.display_name)


def _context_hint(
    *,
    has_active_design: bool,
    has_pending_proposal: bool,
    selected_node_ids: list[str],
) -> str:
    if has_pending_proposal:
        return "当前状态：存在待确认的候选修改；应用或放弃后再继续调整。"
    if selected_node_ids:
        return f"当前状态：已选中 {len(selected_node_ids)} 个节点，可询问功能或描述修改。"
    if has_active_design:
        return "当前状态：已有流程草稿，可继续解释、修改或进行沙箱测试。"
    return "当前状态：尚未开始构建流程。"


def _general_actions() -> list[ConversationSuggestedAction]:
    return [
        ConversationSuggestedAction(
            action="start_workflow_build",
            label="构建论文分析流程",
            message="构建一个论文分析流程",
        ),
        ConversationSuggestedAction(
            action="start_workflow_build",
            label="构建风险评估流程",
            message="构建一个 MRONJ 风险评估流程",
        ),
        ConversationSuggestedAction(
            action="inspect_capability",
            label="查看原子能力",
            message="有哪些原子能力？",
        ),
    ]
