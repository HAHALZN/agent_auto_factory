from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Protocol

import httpx
from agent_contracts import (
    AgentRuntimeRequest,
    AgentRuntimeResult,
    AgentStepAction,
    AgentToolLock,
)
from agent_contracts.base import JsonObject
from jsonschema import Draft202012Validator
from pydantic import TypeAdapter, ValidationError

ToolExecutor = Callable[[JsonObject], Awaitable[JsonObject]]


class AgentModel(Protocol):
    async def next_step(
        self,
        *,
        request: AgentRuntimeRequest,
        state: JsonObject,
        observations: list[JsonObject],
    ) -> JsonObject: ...


class OpenAICompatibleAgentModel:
    def __init__(self, *, base_url: str, api_key: str, model: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model

    async def next_step(
        self,
        *,
        request: AgentRuntimeRequest,
        state: JsonObject,
        observations: list[JsonObject],
    ) -> JsonObject:
        allowed = [
            {
                "tool_id": item.tool_id,
                "version": item.version,
                "sha256": item.sha256,
            }
            for item in request.agent.tool_allowlist
        ]
        prompt = {
            "objective": request.stage.objective,
            "input": state,
            "observations": observations,
            "allowed_tools": allowed,
            "output_schema": request.stage.output_schema,
            "allowed_actions": ["CALL_TOOL", "COMPLETE", "DELEGATE_HUMAN"],
            "constraints": [
                "Return exactly one JSON action object.",
                "Never propose graph, topology, or workflow revision changes.",
                "Use only an exact tool id/version/hash from allowed_tools.",
            ],
        }
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "model": self.model,
                    "messages": [
                        {
                            "role": "system",
                            "content": "You are a constrained workflow stage executor.",
                        },
                        {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
                    ],
                    "response_format": {"type": "json_object"},
                    "temperature": 0,
                },
            )
        response.raise_for_status()
        payload = response.json()
        content = payload["choices"][0]["message"]["content"]
        value = json.loads(content)
        if not isinstance(value, dict):
            raise ValueError("agent model response must be a JSON object")
        return value


class ConstrainedAgentRuntime:
    """Execute a non-recursive, hash-locked Agent Provider inside strict budgets."""

    def __init__(
        self,
        model: AgentModel,
        tools: dict[tuple[str, str, str], ToolExecutor],
    ) -> None:
        self.model = model
        self.tools = tools
        self.action_adapter = TypeAdapter(AgentStepAction)

    async def execute(self, request: AgentRuntimeRequest) -> AgentRuntimeResult:
        approval_error = _approval_error(request)
        if approval_error:
            return AgentRuntimeResult(
                status="FAILED",
                reason=approval_error,
                model_steps=0,
                tool_calls=0,
            )
        try:
            async with asyncio.timeout(request.agent.timeout_seconds):
                return await self._execute_with_budget(request)
        except TimeoutError:
            return AgentRuntimeResult(
                status="FAILED",
                reason="agent provider timed out",
                model_steps=request.agent.max_model_steps,
                tool_calls=0,
            )

    async def _execute_with_budget(self, request: AgentRuntimeRequest) -> AgentRuntimeResult:
        state = dict(request.input)
        observations: list[JsonObject] = []
        tool_calls = 0
        locks = {
            (item.tool_id, item.version, item.sha256): item
            for item in request.agent.tool_allowlist
        }
        for model_step in range(1, request.agent.max_model_steps + 1):
            raw_action = await self.model.next_step(
                request=request,
                state=state,
                observations=observations,
            )
            try:
                action = self.action_adapter.validate_python(raw_action)
            except ValidationError as exc:
                return AgentRuntimeResult(
                    status="FAILED",
                    reason="agent returned an invalid action",
                    model_steps=model_step,
                    tool_calls=tool_calls,
                    validation_errors=[error["msg"] for error in exc.errors()],
                )
            if action.action == "DELEGATE_HUMAN":
                return AgentRuntimeResult(
                    status="DELEGATION_REQUIRED",
                    reason=action.reason,
                    partial_result=action.partial_result,
                    model_steps=model_step,
                    tool_calls=tool_calls,
                )
            if action.action == "COMPLETE":
                forbidden = {"graph", "graph_patch", "topology", "workflow_revision"} & set(
                    action.output
                )
                if forbidden and request.production:
                    return AgentRuntimeResult(
                        status="FAILED",
                        reason="agent cannot modify top-level graph during a production run",
                        model_steps=model_step,
                        tool_calls=tool_calls,
                    )
                errors = _validate_output(request, action.output)
                return AgentRuntimeResult(
                    status="SUCCEEDED" if not errors else "FAILED",
                    output=action.output if not errors else {},
                    reason=None if not errors else "stage output validation failed",
                    model_steps=model_step,
                    tool_calls=tool_calls,
                    validation_errors=errors,
                )
            tool_calls += 1
            if tool_calls > request.agent.max_tool_calls:
                return AgentRuntimeResult(
                    status="FAILED",
                    reason="agent tool-call budget exhausted",
                    model_steps=model_step,
                    tool_calls=request.agent.max_tool_calls,
                )
            key = (action.tool_id, action.tool_version, action.tool_sha256)
            lock = locks.get(key)
            executor = self.tools.get(key)
            if lock is None or executor is None:
                return AgentRuntimeResult(
                    status="FAILED",
                    reason="tool is not present in the release hash-locked allowlist",
                    model_steps=model_step,
                    tool_calls=tool_calls,
                )
            observations.append(
                {
                    "tool_id": action.tool_id,
                    "output": await executor(action.input),
                }
            )
        return AgentRuntimeResult(
            status="FAILED",
            reason="agent model-step budget exhausted",
            model_steps=request.agent.max_model_steps,
            tool_calls=tool_calls,
        )


def _approval_error(request: AgentRuntimeRequest) -> str | None:
    privileged = any(_tool_requires_approval(item) for item in request.agent.tool_allowlist)
    if privileged and not request.agent.approved:
        return "side-effecting or external-transfer agent provider is not approved"
    return None


def _tool_requires_approval(tool: AgentToolLock) -> bool:
    return tool.side_effect in {"notify", "write", "destructive"} or tool.external_transfer


def _validate_output(request: AgentRuntimeRequest, output: JsonObject) -> list[str]:
    errors = [
        f"{'.'.join(str(part) for part in error.absolute_path) or '$'}: {error.message}"
        for error in Draft202012Validator(request.stage.output_schema).iter_errors(output)
    ]
    acceptance = request.stage.acceptance_policy
    if acceptance.min_confidence is not None:
        confidence = output.get("confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
            errors.append("confidence: a numeric confidence value is required")
        elif confidence < acceptance.min_confidence:
            errors.append(f"confidence: must be at least {acceptance.min_confidence}")
    if acceptance.evidence_field:
        evidence = output.get(acceptance.evidence_field)
        if evidence in (None, "", []):
            errors.append(f"{acceptance.evidence_field}: evidence is required")
    return sorted(errors)
