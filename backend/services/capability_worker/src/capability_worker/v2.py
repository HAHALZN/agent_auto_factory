from __future__ import annotations

import json
from time import monotonic

import httpx
from agent_contracts import (
    CapabilityPackageSpec,
    InvokePackagedCapabilityRequest,
    PackagedCapabilityResult,
    content_sha256,
)
from agent_contracts.base import JsonObject
from builtin_capabilities.executors import ExecutorRegistry
from jsonschema import Draft202012Validator, ValidationError
from pydantic import ValidationError as PydanticValidationError


class PackagedCapabilityExecutor:
    """Execute immutable package entrypoints without loading arbitrary Python code."""

    def __init__(self, function_registry: ExecutorRegistry) -> None:
        self.function_registry = function_registry

    async def invoke(
        self,
        request: InvokePackagedCapabilityRequest,
    ) -> PackagedCapabilityResult:
        started = monotonic()
        try:
            entrypoint, input_schema, output_schema = _resolve_member(request)
            Draft202012Validator(input_schema).validate(request.input)
            output = await self._dispatch(
                package=request.package,
                entrypoint=entrypoint,
                invocation_id=request.invocation_id,
                value=request.input,
            )
            directive = output.get("_execution")
            if isinstance(directive, dict) and directive.get("type") == "DELEGATION_REQUIRED":
                delegation_request = directive.get("human_task")
                if not isinstance(delegation_request, dict):
                    raise ValueError("delegation directive requires a human_task object")
                partial = {key: value for key, value in output.items() if key != "_execution"}
                return PackagedCapabilityResult(
                    invocation_id=request.invocation_id,
                    status="DELEGATION_REQUIRED",
                    output=partial,
                    delegation_request=delegation_request,
                    metrics={"latency_seconds": monotonic() - started},
                )
            Draft202012Validator(output_schema).validate(output)
            return PackagedCapabilityResult(
                invocation_id=request.invocation_id,
                status="SUCCEEDED",
                output=output,
                metrics={"latency_seconds": monotonic() - started},
            )
        except Exception as exc:
            return PackagedCapabilityResult(
                invocation_id=request.invocation_id,
                status="FAILED",
                error=str(exc)[:2_000] or type(exc).__name__,
                metrics={"latency_seconds": monotonic() - started},
                failure_category=_failure_category(exc),
            )

    async def _dispatch(
        self,
        *,
        package: CapabilityPackageSpec,
        entrypoint: str,
        invocation_id: str,
        value: JsonObject,
    ) -> JsonObject:
        if package.runtime_kind == "function":
            if package.artifact_ref != "builtin://registry":
                raise PermissionError(
                    "function packages must use the pre-registered builtin://registry artifact"
                )
            result = await self.function_registry.require(entrypoint)(value)
            if not isinstance(result, dict):
                raise TypeError("function package entrypoint returned a non-object result")
            return result
        if package.runtime_kind in {"http", "container"}:
            endpoint = _endpoint(package.artifact_ref, entrypoint)
            async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=5.0)) as client:
                response = await client.post(
                    endpoint,
                    json={"input": value, "invocation_id": invocation_id},
                )
            response.raise_for_status()
            return _http_output(response.json())
        if package.runtime_kind == "mcp":
            async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=5.0)) as client:
                response = await client.post(
                    package.artifact_ref,
                    json={
                        "jsonrpc": "2.0",
                        "id": invocation_id,
                        "method": "tools/call",
                        "params": {"name": entrypoint, "arguments": value},
                    },
                )
            response.raise_for_status()
            return _mcp_output(response.json())
        raise ValueError(f"unsupported package runtime kind: {package.runtime_kind}")


def _resolve_member(
    request: InvokePackagedCapabilityRequest,
) -> tuple[str, JsonObject, JsonObject]:
    reference = request.capability_ref
    capability = next(
        (
            item
            for item in request.package.capabilities
            if item.id == reference.id and item.version == reference.version
        ),
        None,
    )
    if capability is not None:
        actual_sha256 = capability.content_sha256 or content_sha256(capability)
        if reference.content_sha256 and actual_sha256 != reference.content_sha256:
            raise PermissionError("capability content hash does not match the release lock")
        if not capability.runtime_entrypoint:
            raise ValueError("capability package member has no runtime entrypoint")
        return (
            capability.runtime_entrypoint,
            capability.input_schema,
            capability.output_schema,
        )
    skill = next(
        (
            item
            for item in request.package.skills
            if item.id == reference.id and item.version == reference.version
        ),
        None,
    )
    if skill is None:
        raise KeyError(f"package does not contain {reference.id}@{reference.version}")
    actual_sha256 = skill.content_sha256 or content_sha256(skill)
    if reference.content_sha256 and actual_sha256 != reference.content_sha256:
        raise PermissionError("skill content hash does not match the release lock")
    if not skill.runtime_entrypoint:
        raise ValueError("skill package member has no runtime entrypoint")
    return skill.runtime_entrypoint, skill.input_schema, skill.output_schema


def _endpoint(base: str, entrypoint: str) -> str:
    if not base.startswith(("http://", "https://")):
        raise ValueError("HTTP and deployed container packages require an HTTP(S) artifact_ref")
    return f"{base.rstrip('/')}/{entrypoint.lstrip('/')}"


def _http_output(raw: object) -> JsonObject:
    if not isinstance(raw, dict):
        raise TypeError("package HTTP endpoint returned a non-object response")
    candidate = raw.get("output", raw)
    if not isinstance(candidate, dict):
        raise TypeError("package HTTP endpoint output is not an object")
    return candidate


def _mcp_output(raw: object) -> JsonObject:
    if not isinstance(raw, dict):
        raise TypeError("MCP server returned a non-object response")
    if raw.get("error"):
        raise RuntimeError(f"MCP tool call failed: {raw['error']}")
    result = raw.get("result")
    if isinstance(result, dict) and isinstance(result.get("structuredContent"), dict):
        return dict(result["structuredContent"])
    if isinstance(result, dict):
        for item in result.get("content") or []:
            if isinstance(item, dict) and item.get("type") == "text":
                parsed = json.loads(str(item.get("text") or "{}"))
                if isinstance(parsed, dict):
                    return parsed
    raise TypeError("MCP tool result has no structured object output")


def _failure_category(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        if exc.response.status_code in {401, 403}:
            return "POLICY_FAILURE"
        if exc.response.status_code >= 500 or exc.response.status_code == 429:
            return "TRANSIENT_FAILURE"
        return "CAPABILITY_FAILURE"
    if isinstance(exc, (httpx.TimeoutException, httpx.NetworkError)):
        return "TRANSIENT_FAILURE"
    if isinstance(exc, (ValidationError, PydanticValidationError)):
        return "QUALITY_FAILURE"
    if isinstance(exc, PermissionError):
        return "POLICY_FAILURE"
    return "CAPABILITY_FAILURE"
