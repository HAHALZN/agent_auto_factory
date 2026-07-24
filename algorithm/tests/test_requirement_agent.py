from __future__ import annotations

import pytest
from agent_contracts import ConversationIntent, ConversationRouteRequest, RequirementAgentMode
from algorithm_core import CapabilityCatalog, RequirementUnderstandingAgent
from builtin_capabilities.catalog import builtin_manifests
from langgraph.checkpoint.memory import MemorySaver
from model_gateway import ModelProfile


class FakeGateway:
    def __init__(self, outputs: list[dict[str, object]]) -> None:
        self.outputs = outputs

    async def structured_generate(self, **_: object) -> object:
        class Response:
            def __init__(self, output: dict[str, object]) -> None:
                self.output = output

        return Response(self.outputs.pop(0))


def _profile() -> ModelProfile:
    return ModelProfile(
        id="test",
        version="1.0.0",
        base_url="https://model.example.test",
        model="test-model",
        api_key_secret_ref="test://key",  # noqa: S106 - secret reference
    )


@pytest.mark.asyncio
async def test_document_analysis_natural_language_reaches_build_confirmation() -> None:
    agent = RequirementUnderstandingAgent(
        gateway=FakeGateway(
            [
                {
                    "intent": "workflow_build",
                    "input_description": "一篇上传文章",
                    "input_type": "document",
                    "processing_goal": "文章内容分析",
                    "expected_output": "结构化分析报告",
                    "reply": "已理解文章分析需求，可生成候选流程。",
                }
            ]
        ),
        profile=_profile(),
        checkpointer=MemorySaver(),
    )
    response = await agent.turn(
        ConversationRouteRequest(
            message="我想上传一篇文章，然后得到文章的分析结果",
            client_session_id="browser-a",
        ),
        capabilities=CapabilityCatalog(builtin_manifests()).retrieve(query=""),
        thread_id="requirement-session:test",
    )

    assert response.intent is ConversationIntent.WORKFLOW_BUILD
    assert response.mode is RequirementAgentMode.BUILD_CONFIRMATION
    assert response.build_ready is True
    assert response.confirmed_facts["input_type"] == "document"


@pytest.mark.asyncio
async def test_requirement_agent_restores_facts_and_asks_one_question() -> None:
    agent = RequirementUnderstandingAgent(
        gateway=FakeGateway(
            [
                {
                    "intent": "workflow_build",
                    "input_description": "病历文本",
                    "input_type": "text",
                    "processing_goal": "风险评估",
                    "expected_output": None,
                    "missing_facts": [
                        {
                            "question": "最终希望输出风险等级还是完整报告？",
                            "category": "design_decision",
                        },
                        {
                            "question": "是否需要人工审核？",
                            "category": "design_decision",
                        },
                    ],
                    "reply": "我还需要确认最终输出。",
                },
                {
                    "intent": "workflow_build",
                    "expected_output": "风险等级和报告",
                    "reply": "信息已完整。",
                },
            ]
        ),
        profile=_profile(),
        checkpointer=MemorySaver(),
    )
    first = await agent.turn(
        ConversationRouteRequest(message="分析病历中的风险", client_session_id="browser-a"),
        capabilities=[],
        thread_id="requirement-session:test",
    )
    second = await agent.turn(
        ConversationRouteRequest(message="输出风险等级和完整报告", client_session_id="browser-a"),
        capabilities=[],
        thread_id="requirement-session:test",
    )

    assert first.mode is RequirementAgentMode.REQUIREMENT_DISCOVERY
    assert first.missing_facts == ["最终希望输出风险等级还是完整报告？"]
    assert second.build_ready is True
    assert second.confirmed_facts["input_description"] == "病历文本"


@pytest.mark.asyncio
async def test_general_greeting_does_not_reuse_prior_workflow_as_build_trigger() -> None:
    agent = RequirementUnderstandingAgent(
        gateway=FakeGateway(
            [
                {
                    "intent": "workflow_build",
                    "input_description": "一篇上传文章",
                    "input_type": "document",
                    "processing_goal": "文章内容分析",
                    "expected_output": "结构化分析报告",
                    "reply": "已理解文章分析需求。",
                },
                {
                    "intent": "general_qa",
                    "reply": "你好，请告诉我你想实现的业务需求。",
                },
                {
                    "intent": "workflow_build",
                    "reply": "继续处理刚才的文章分析需求。",
                },
            ]
        ),
        profile=_profile(),
        checkpointer=MemorySaver(),
    )
    def request(message: str) -> ConversationRouteRequest:
        return ConversationRouteRequest(
            message=message,
            client_session_id="browser-a",
        )

    await agent.turn(
        request("我想上传一篇文章，然后得到分析报告"),
        capabilities=[],
        thread_id="requirement-session:greeting",
    )
    greeting = await agent.turn(
        request("你好"),
        capabilities=[],
        thread_id="requirement-session:greeting",
    )
    resumed = await agent.turn(
        request("继续刚才的需求"),
        capabilities=[],
        thread_id="requirement-session:greeting",
    )

    assert greeting.intent is ConversationIntent.GENERAL_QA
    assert greeting.mode is RequirementAgentMode.GENERAL
    assert greeting.confirmed_facts == {}
    assert greeting.build_ready is False
    assert resumed.build_ready is True
    assert resumed.confirmed_facts["input_description"] == "一篇上传文章"


@pytest.mark.asyncio
async def test_runtime_file_is_not_a_build_blocking_question() -> None:
    agent = RequirementUnderstandingAgent(
        gateway=FakeGateway(
            [
                {
                    "intent": "workflow_build",
                    "input_description": "用户上传的论文文件",
                    "input_type": "document",
                    "processing_goal": "提取并分析论文内容",
                    "expected_output": "中文结构化论文分析结果",
                    "missing_facts": [
                        {
                            "question": "请确认已上传论文文件。",
                            "category": "runtime_input",
                        }
                    ],
                    "reply": "请先上传论文文件。",
                }
            ]
        ),
        profile=_profile(),
        checkpointer=MemorySaver(),
    )

    response = await agent.turn(
        ConversationRouteRequest(
            message="文件上传的论文分析",
            client_session_id="browser-file",
        ),
        capabilities=[],
        thread_id="requirement-session:file",
    )

    assert response.mode is RequirementAgentMode.BUILD_CONFIRMATION
    assert response.build_ready is True
    assert response.missing_facts == []
    assert "沙箱测试或正式调用时提供" in response.reply


@pytest.mark.asyncio
async def test_optional_design_preference_does_not_extend_complete_discovery() -> None:
    agent = RequirementUnderstandingAgent(
        gateway=FakeGateway(
            [
                {
                    "intent": "workflow_build",
                    "input_description": "用户上传的论文文件",
                    "input_type": "document",
                    "processing_goal": "提取并分析论文内容",
                    "expected_output": "包含要点、方法、结论和局限的中文结构化结果",
                    "missing_facts": [
                        {
                            "question": "是否需要固定输出字段顺序？",
                            "category": "design_decision",
                        }
                    ],
                    "reply": "请确认字段顺序。",
                }
            ]
        ),
        profile=_profile(),
        checkpointer=MemorySaver(),
    )

    response = await agent.turn(
        ConversationRouteRequest(
            message="上传论文并输出中文结构化分析",
            client_session_id="browser-complete",
        ),
        capabilities=[],
        thread_id="requirement-session:complete",
    )

    assert response.mode is RequirementAgentMode.BUILD_CONFIRMATION
    assert response.build_ready is True
    assert response.missing_facts == []
