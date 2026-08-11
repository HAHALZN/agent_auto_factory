from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from agent_contracts import (
    AgentPlanItem,
    AgentPlanReview,
    PendingDecision,
    PlanCapabilityRef,
    PlanItemStatus,
    RequirementFact,
)

if TYPE_CHECKING:
    from algorithm_core.v2_planning import GoalDAG, RetrievedCandidate

from algorithm_core.v2_field_display import field_displays


class PlanPresenter:
    """Project validated planning data into a business-readable plan review."""

    def present(
        self,
        *,
        goal: GoalDAG,
        revision: int,
        candidates: Sequence[RetrievedCandidate],
        selected: Sequence[RetrievedCandidate],
        active: Mapping[str, RequirementFact],
        pending_decision: PendingDecision | None,
    ) -> AgentPlanReview:
        visible = list(selected) if selected else list(candidates[:5])
        selected_keys = {_candidate_key(item) for item in selected}
        available = {key.split(".", 1)[1] for key in active if key.startswith("input.")}
        explicit_steps = _string_list(active, "goal.steps")
        items = (
            [
                AgentPlanItem(
                    id=f"plan_{index}_{_safe_id(node.id)}",
                    order=index,
                    title=node.description,
                    description="用户明确指定的业务阶段",
                    status=(
                        PlanItemStatus.NEEDS_INPUT
                        if pending_decision is not None and index == len(goal.nodes)
                        else PlanItemStatus.READY
                    ),
                    expected_outputs=sorted(node.required_outputs),
                    depends_on=[f"plan_{index - 1}_{_safe_id(goal.nodes[index - 2].id)}"]
                    if index > 1
                    else [],
                    blocking_reason=(
                        pending_decision.question
                        if pending_decision is not None and index == len(goal.nodes)
                        else None
                    ),
                )
                for index, node in enumerate(goal.nodes, start=1)
            ]
            if explicit_steps
            else []
        )
        previous_ids: list[str] = []
        for index, item in enumerate(
            [] if explicit_steps else visible,
            start=len(items) + 1,
        ):
            capability = item.capability
            selected_for_graph = _candidate_key(item) in selected_keys
            missing = sorted(set(capability.requires) - available)
            input_fields = field_displays(capability.input_schema, capability.requires)
            output_fields = field_displays(capability.output_schema, capability.provides)
            input_labels = {item.key: item.label for item in input_fields}
            if selected_for_graph:
                status = PlanItemStatus.READY
                blocking_reason = None
                available.update(capability.provides)
            elif missing:
                status = PlanItemStatus.NEEDS_INPUT
                blocking_reason = f"缺少输入：{'、'.join(input_labels[key] for key in missing)}"
            else:
                status = PlanItemStatus.BLOCKED
                blocking_reason = "候选能力尚未进入可执行组合"
            plan_id = f"plan_{index}_{_safe_id(capability.id)}"
            alternatives = [
                _capability_ref(other)
                for other in candidates
                if other.capability.id != capability.id
                and other.capability.planning.stage == capability.planning.stage
            ][:2]
            items.append(
                AgentPlanItem(
                    id=plan_id,
                    order=index,
                    title=_display_name(item),
                    description=_description(item),
                    status=status,
                    required_inputs=list(capability.requires),
                    expected_outputs=list(capability.provides),
                    input_fields=input_fields,
                    output_fields=output_fields,
                    selected_capability=_capability_ref(item),
                    alternative_capabilities=alternatives,
                    depends_on=previous_ids[-1:] if selected_for_graph else [],
                    risk_level=item.risk.level,
                    blocking_reason=blocking_reason,
                )
            )
            previous_ids.append(plan_id)

        confirmable = bool(selected) and pending_decision is None
        excluded_scope = _string_list(active, "goal.excluded_steps")
        assumptions = _assumptions(active)
        risks = list(
            dict.fromkeys(
                reason
                for item in visible
                if item.risk.level != "low"
                for reason in item.risk.reasons
            )
        )
        if confirmable:
            validation_summary = [
                f"已找到 {len(selected)} 个可以按数据依赖连接的能力",
                "方案确认后才会生成 Workflow Draft 并更新画布",
            ]
            summary = "目标、能力依赖和风险检查已经完成，可以确认计划。"
        elif candidates:
            validation_summary = [
                "已找到语义相关能力，但尚未形成完整的可执行组合",
                "需要先补齐关键结果或入口输入，画布不会提前更新",
            ]
            summary = "已经形成候选计划，但仍有一项关键信息需要确认。"
        else:
            validation_summary = ["当前能力目录没有覆盖该业务目标的可用组合"]
            summary = "当前需求尚不能映射为可交付的 Agent 计划。"
        return AgentPlanReview(
            revision=revision,
            title=f"{goal.description[:180]} Agent 计划",
            objective=goal.description,
            summary=summary,
            items=items,
            included_scope=[item.title for item in items],
            excluded_scope=excluded_scope,
            assumptions=assumptions,
            risks=risks,
            pending_decision=pending_decision,
            confirmable=confirmable,
            validation_summary=validation_summary,
        )


def _candidate_key(item: RetrievedCandidate) -> tuple[str, str, str]:
    return (item.node_kind.value, item.capability.id, item.capability.version)


def _capability_ref(item: RetrievedCandidate) -> PlanCapabilityRef:
    return PlanCapabilityRef(
        id=item.capability.id,
        version=item.capability.version,
        display_name=_display_name(item),
        reason="；".join(item.reasons),
    )


def _display_name(item: RetrievedCandidate) -> str:
    capability = item.capability
    for locale in ("zh-CN", "zh_CN", "en"):
        localized = capability.display.get(locale)
        if localized and isinstance(localized.get("display_name"), str):
            return str(localized["display_name"])
    return capability.id


def _description(item: RetrievedCandidate) -> str:
    capability = item.capability
    for locale in ("zh-CN", "zh_CN", "en"):
        localized = capability.display.get(locale)
        if localized and isinstance(localized.get("description"), str):
            return str(localized["description"])
    return next(iter(capability.planning.intents), capability.id)


def _string_list(active: Mapping[str, RequirementFact], key: str) -> list[str]:
    fact = active.get(key)
    if fact is None or not isinstance(fact.value, list):
        return []
    return [str(item) for item in fact.value if str(item)]


def _assumptions(active: Mapping[str, RequirementFact]) -> list[str]:
    return [f"{key}={fact.value}" for key, fact in active.items() if fact.status.value == "assumed"]


def _safe_id(value: str) -> str:
    return "".join(character if character.isalnum() else "_" for character in value)
