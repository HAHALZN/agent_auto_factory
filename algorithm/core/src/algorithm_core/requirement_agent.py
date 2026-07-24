from __future__ import annotations

import json
from typing import Any, Literal, TypedDict

from agent_contracts import (
    CapabilityManifest,
    ConversationIntent,
    ConversationRouteRequest,
    ConversationRouteResponse,
    ConversationSuggestedAction,
    RequirementAgentMode,
)
from agent_contracts.base import JsonObject
from langgraph.graph import END, START, StateGraph
from model_gateway import ModelGateway, ModelGatewayError, ModelProfile
from pydantic import BaseModel, Field


class RequirementAgentUnavailable(RuntimeError):
    """The configured structured model cannot safely serve a conversation turn."""


class RequirementUnderstanding(TypedDict, total=False):
    intent: Literal[
        "general_qa",
        "capability_qa",
        "workflow_build",
        "workflow_edit",
        "agent_configuration",
    ]
    input_description: str | None
    input_type: str | None
    processing_goal: str | None
    expected_output: str | None
    business_rules: list[str]
    approval_requirements: list[str]
    failure_requirements: list[str]
    integration_requirements: list[str]
    missing_facts: list[JsonObject]
    reply: str


class RequirementOpenQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    category: Literal["design_decision", "runtime_input", "optional_preference"] = Field(
        description=(
            "design_decision changes the workflow graph or configuration; runtime_input is data "
            "supplied only when testing or running the built workflow; optional_preference does "
            "not block a candidate workflow."
        )
    )


class RequirementUnderstandingOutput(BaseModel):
    intent: Literal[
        "general_qa",
        "capability_qa",
        "workflow_build",
        "workflow_edit",
        "agent_configuration",
    ] = Field(
        description=(
            "Use capability_qa only when the user explicitly asks what platform capabilities "
            "or a node can do. Use workflow_build when the user describes a desired input, "
            "processing task, or output for a new workflow."
        )
    )
    input_description: str | None = None
    input_type: str | None = None
    processing_goal: str | None = None
    expected_output: str | None = None
    business_rules: list[str] = Field(default_factory=list, max_length=5)
    approval_requirements: list[str] = Field(default_factory=list, max_length=3)
    failure_requirements: list[str] = Field(default_factory=list, max_length=3)
    integration_requirements: list[str] = Field(default_factory=list, max_length=3)
    missing_facts: list[RequirementOpenQuestion] = Field(default_factory=list, max_length=5)
    reply: str = Field(min_length=1, max_length=2000)


class RequirementAgentState(TypedDict, total=False):
    request: JsonObject
    capabilities: list[JsonObject]
    facts: JsonObject
    understanding: RequirementUnderstanding
    response: JsonObject


class RequirementUnderstandingAgent:
    """A checkpointable LangGraph for business requirement discovery.

    The graph deliberately owns only conversation execution state. Builder remains the
    authority for requirements, manifests, revisions, and audit records.
    """

    def __init__(
        self,
        *,
        gateway: ModelGateway,
        profile: ModelProfile,
        checkpointer: Any | None = None,
    ) -> None:
        self.gateway = gateway
        self.profile = profile
        self.graph = self._compile(checkpointer)

    async def turn(
        self,
        request: ConversationRouteRequest,
        *,
        capabilities: list[CapabilityManifest],
        thread_id: str,
    ) -> ConversationRouteResponse:
        try:
            state = await self.graph.ainvoke(
                {
                    "request": request.model_dump(mode="json"),
                    "capabilities": [item.model_dump(mode="json") for item in capabilities],
                },
                config={
                    "configurable": {
                        "thread_id": thread_id,
                        "checkpoint_ns": "requirement-agent",
                    }
                },
            )
        except ModelGatewayError as exc:
            raise RequirementAgentUnavailable(
                "需求理解 Agent 暂不可用：模型服务请求失败或不支持结构化输出，请稍后重试。"
            ) from exc
        except (ValueError, TypeError) as exc:
            raise RequirementAgentUnavailable(
                "需求理解 Agent 暂不可用：模型返回的结构化结果无效。"
            ) from exc
        return ConversationRouteResponse.model_validate(state["response"])

    def _compile(self, checkpointer: Any | None) -> Any:
        graph: Any = StateGraph(RequirementAgentState)
        graph.add_node("understand", self._understand)
        graph.add_node("merge_facts", self._merge_facts)
        graph.add_node("compose_response", self._compose_response)
        graph.add_edge(START, "understand")
        graph.add_edge("understand", "merge_facts")
        graph.add_edge("merge_facts", "compose_response")
        graph.add_edge("compose_response", END)
        return graph.compile(checkpointer=checkpointer)

    async def _understand(self, state: RequirementAgentState) -> JsonObject:
        request = ConversationRouteRequest.model_validate(state["request"])
        capabilities = [
            CapabilityManifest.model_validate(item) for item in state["capabilities"]
        ]
        response = await self.gateway.structured_generate(
            profile=self.profile,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are the business requirement understanding agent for a workflow "
                        "builder. Understand the user's natural language, never require workflow "
                        "terminology, and never invent integrations or capabilities. "
                        "Extract input, processing goal, expected output and constraints. "
                        "Use capability_qa only for an explicit question about platform "
                        "capabilities, atomic capabilities, or what a selected node can do. "
                        "When the user describes an automation they want, use workflow_build; "
                        "do not turn it into capability_qa merely because matching capabilities "
                        "are available. For example, '我想上传一篇文章，然后得到文章的分析结果' "
                        "is workflow_build. For a selected node that needs configuration, use "
                        "agent_configuration. This conversation designs a workflow; the actual "
                        "file, document, message, or record is supplied later during sandbox "
                        "testing or production execution. Never ask the user to upload or confirm "
                        "runtime data before building. Classify such prerequisites as "
                        "runtime_input, not design_decision. Ask at most one highest-impact "
                        "design_decision that changes the graph or node configuration. "
                        "Reply in concise Chinese."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "message": request.message,
                            "has_active_design": request.has_active_design,
                            "selected_node_ids": request.selected_node_ids,
                            "previous_facts": state.get("facts", {}),
                            "available_capabilities": [
                                {
                                    "id": item.id,
                                    "name": item.display_name,
                                    "description": item.description,
                                    "requires": item.requires,
                                    "provides": item.provides,
                                }
                                for item in capabilities[:20]
                            ],
                        },
                        ensure_ascii=False,
                    ),
                },
            ],
            output_schema=RequirementUnderstandingOutput.model_json_schema(),
        )
        parsed = RequirementUnderstandingOutput.model_validate(response.output)
        return {"understanding": parsed.model_dump(mode="json")}

    @staticmethod
    def _merge_facts(state: RequirementAgentState) -> JsonObject:
        facts = dict(state.get("facts", {}))
        understanding = state["understanding"]
        for key in (
            "input_description",
            "input_type",
            "processing_goal",
            "expected_output",
        ):
            value = understanding.get(key)
            if isinstance(value, str) and value.strip():
                facts[key] = value.strip()
        for key in (
            "business_rules",
            "approval_requirements",
            "failure_requirements",
            "integration_requirements",
        ):
            value = understanding.get(key)
            if isinstance(value, list) and value:
                facts[key] = value
        return {"facts": facts}

    @staticmethod
    def _compose_response(state: RequirementAgentState) -> JsonObject:
        request = ConversationRouteRequest.model_validate(state["request"])
        understanding = state["understanding"]
        facts = state.get("facts", {})
        intent = str(understanding["intent"])
        missing = [
            str(item["question"])
            for item in understanding.get("missing_facts", [])
            if isinstance(item, dict)
            and item.get("category") == "design_decision"
            and str(item.get("question", "")).strip()
        ]
        required = ["input_description", "processing_goal", "expected_output"]
        missing_required = [key for key in required if not facts.get(key)]
        if missing_required:
            defaults = {
                "input_description": "需要处理什么输入？",
                "processing_goal": "需要进行什么处理？",
                "expected_output": "最终希望得到什么结果？",
            }
            missing = [missing[0]] if missing else [defaults[missing_required[0]]]

        capability_matches = RequirementUnderstandingAgent._capability_matches(
            request.message,
            [CapabilityManifest.model_validate(item) for item in state["capabilities"]],
        )
        if intent == "general_qa":
            return {
                "response": ConversationRouteResponse(
                    intent=ConversationIntent.GENERAL_QA,
                    reply=understanding["reply"],
                    mode=RequirementAgentMode.GENERAL,
                    confirmed_facts={},
                    missing_facts=[],
                    build_ready=False,
                ).model_dump(mode="json")
            }
        if intent == "capability_qa":
            return {
                "response": ConversationRouteResponse(
                    intent=ConversationIntent.CAPABILITY_QA,
                    reply=understanding["reply"],
                    capabilities=(
                        capability_matches[:5]
                        or [
                            CapabilityManifest.model_validate(item)
                            for item in state["capabilities"][:5]
                        ]
                    ),
                    mode=RequirementAgentMode.GENERAL,
                    confirmed_facts=facts,
                    missing_facts=[],
                ).model_dump(mode="json")
            }
        if intent == "agent_configuration":
            return {
                "response": ConversationRouteResponse(
                    intent=ConversationIntent.WORKFLOW_EDIT,
                    reply=understanding["reply"],
                    mode=RequirementAgentMode.AGENT_CONFIGURATION,
                    confirmed_facts=facts,
                    missing_facts=missing[:1],
                ).model_dump(mode="json")
            }
        if intent == "workflow_edit":
            return {
                "response": ConversationRouteResponse(
                    intent=ConversationIntent.WORKFLOW_EDIT,
                    reply=understanding["reply"],
                    mode=RequirementAgentMode.DESIGNING,
                    confirmed_facts=facts,
                    missing_facts=missing[:1],
                ).model_dump(mode="json")
            }
        if intent == "workflow_build" and not missing_required:
            return {
                "response": ConversationRouteResponse(
                    intent=ConversationIntent.WORKFLOW_BUILD,
                    reply=RequirementUnderstandingAgent._build_confirmation_reply(facts),
                    mode=RequirementAgentMode.BUILD_CONFIRMATION,
                    confirmed_facts=facts,
                    missing_facts=[],
                    build_ready=True,
                    suggested_actions=[
                        ConversationSuggestedAction(
                            action="start_workflow_build",
                            label="开始构建候选流程",
                            message=request.message,
                        )
                    ],
                ).model_dump(mode="json")
            }
        return {
            "response": ConversationRouteResponse(
                intent=ConversationIntent.GENERAL_QA,
                reply=understanding["reply"],
                mode=RequirementAgentMode.REQUIREMENT_DISCOVERY,
                confirmed_facts=facts,
                missing_facts=missing[:1],
            ).model_dump(mode="json")
        }

    @staticmethod
    def _build_confirmation_reply(facts: JsonObject) -> str:
        def clause(key: str, fallback: str) -> str:
            return str(facts.get(key) or fallback).strip().rstrip("。；;，, ")

        input_description = clause("input_description", "业务输入")
        processing_goal = clause("processing_goal", "目标处理")
        expected_output = clause("expected_output", "业务结果")
        return (
            f"已理解：流程运行时接收{input_description}，完成{processing_goal}，"
            f"产出{expected_output}。现在可以开始构建候选流程；实际文件或数据"
            "将在沙箱测试或正式调用时提供。"
        )

    @staticmethod
    def _capability_matches(
        message: str,
        capabilities: list[CapabilityManifest],
    ) -> list[CapabilityManifest]:
        normalized = message.lower()
        return [
            item
            for item in capabilities
            if normalized in item.id.lower()
            or normalized in item.display_name.lower()
            or any(tag.lower() in normalized for tag in item.tags)
        ]
