from __future__ import annotations

from agent_contracts import RequirementSpec
from agent_contracts.base import JsonObject


_TEXT_FACTS = (
    "input_description",
    "input_type",
    "processing_goal",
    "expected_output",
)
_LIST_FACTS = (
    "business_rules",
    "approval_requirements",
    "failure_requirements",
    "integration_requirements",
)


def requirement_from_conversation(
    *,
    message: str,
    confirmed_facts: JsonObject,
) -> tuple[RequirementSpec, str]:
    """Turn confirmed requirement-agent facts into the canonical planning context.

    A build must not plan from only the final answer in a requirement conversation.
    The returned summary is deliberately also used as the algorithm user message, so
    domain routing (for example, paper analysis) sees the same confirmed context.
    """
    facts = _known_facts(confirmed_facts)
    summary = _summary(message=message, facts=facts)
    rules = _string_list(facts.get("business_rules"))
    failures = _string_list(facts.get("failure_requirements"))
    if failures:
        rules.append("失败处理要求：" + "；".join(failures))
    integrations = _string_list(facts.get("integration_requirements"))
    requirement = RequirementSpec(
        business_goal=summary,
        audience_roles=["业务设计人员"],
        input_schema={
            "type": "object",
            "properties": {"message": {"type": "string"}},
            "required": ["message"],
            "additionalProperties": True,
        },
        output_schema={
            "type": "object",
            "properties": {"result": {}},
            "required": ["result"],
            "additionalProperties": True,
        },
        business_rules=list(dict.fromkeys(rules)),
        approval_requirements=_string_list(facts.get("approval_requirements")),
        confirmed_information={"conversation_facts": facts},
    )
    return requirement, summary


def _known_facts(value: JsonObject) -> JsonObject:
    facts: JsonObject = {}
    for key in _TEXT_FACTS:
        item = value.get(key)
        if isinstance(item, str) and item.strip():
            facts[key] = item.strip()
    for key in _LIST_FACTS:
        items = _string_list(value.get(key))
        if items:
            facts[key] = items
    return facts


def _string_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def _summary(*, message: str, facts: JsonObject) -> str:
    goal = str(facts.get("processing_goal") or "").strip()
    lines = [f"业务目标：{goal or message.strip()}"]
    labels = {
        "input_description": "输入说明",
        "input_type": "输入类型",
        "expected_output": "期望输出",
    }
    for key, label in labels.items():
        value = facts.get(key)
        if isinstance(value, str) and value.strip():
            lines.append(f"{label}：{value.strip()}")
    for key, label in (("business_rules", "业务规则"), ("approval_requirements", "审批要求")):
        values = _string_list(facts.get(key))
        if values:
            lines.append(f"{label}：{'；'.join(values)}")
    return "\n".join(lines)
