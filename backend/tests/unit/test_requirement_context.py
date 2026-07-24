from __future__ import annotations

from builder_api.requirement_context import requirement_from_conversation


def test_confirmed_conversation_facts_are_preserved_for_planning() -> None:
    requirement, context = requirement_from_conversation(
        message="提供的是文件PDF",
        confirmed_facts={
            "input_description": "用户提供的是论文的 PDF 文件。",
            "input_type": "PDF 文件",
            "processing_goal": "提取论文摘要、方法、结果、创新点和局限。",
            "expected_output": "结构化论文分析报告。",
            "business_rules": ["结论必须有原文依据。"],
        },
    )

    assert "论文" in context
    assert "PDF" in context
    assert "论文" in requirement.business_goal
    assert requirement.confirmed_information["conversation_facts"]["input_type"] == "PDF 文件"
