from __future__ import annotations

from time import monotonic

import httpx
from agent_contracts import (
    CapabilitySpec,
    InvokePackagedCapabilityRequest,
    PackagedCapabilityResult,
    ProviderExecutionRequest,
    ProviderKind,
    VersionedResourceRef,
    content_sha256,
)
from builtin_capabilities.runtime_adapters import ExecutorRegistry
from builtin_capabilities.sdk import ProviderExecutorRegistry
from jsonschema import Draft202012Validator, ValidationError
from pydantic import ValidationError as PydanticValidationError

from capability_worker.providers import BuiltinBoundExecutor, builtin_executor_ref


class PackagedCapabilityExecutor:
    """Dispatch signed providers through their exact executor reference.

    There is deliberately no switch on provider kind here.  Deployment-owned
    executor registration performs the kind check, and lookup is by the full
    version/hash locked ``executor_ref``.
    """

    def __init__(self, executor_registry: ProviderExecutorRegistry | ExecutorRegistry) -> None:
        # Transitional constructor support is intentionally local to the
        # worker: public packages cannot register this adapter.
        if isinstance(executor_registry, ExecutorRegistry):
            ref = builtin_executor_ref("python.async")
            registry = ProviderExecutorRegistry([ref])
            registry.register(
                BuiltinBoundExecutor(
                    kind=ProviderKind.FUNCTION, ref=ref, bindings=executor_registry
                )
            )
            self.executor_registry = registry
        else:
            self.executor_registry = executor_registry

    async def invoke(self, request: InvokePackagedCapabilityRequest) -> PackagedCapabilityResult:
        started = monotonic()
        try:
            capability = _resolve_capability(request)
            Draft202012Validator(capability.input_schema).validate(request.input)
            result = await self.executor_registry.require(capability.provider).execute(
                ProviderExecutionRequest(
                    provider=capability.provider,
                    capability_ref=VersionedResourceRef(
                        id=capability.id,
                        version=capability.version,
                        content_sha256=capability.content_sha256 or content_sha256(capability),
                    ),
                    input=request.input,
                    workspace_id=request.workspace_id,
                    run_id=request.run_id,
                    invocation_id=request.invocation_id,
                )
            )
            if result.status == "DELEGATION_REQUIRED":
                if result.delegation_request is None:
                    raise ValueError("delegation result requires a human_task object")
                return PackagedCapabilityResult(
                    invocation_id=request.invocation_id,
                    status="DELEGATION_REQUIRED",
                    output=result.output,
                    delegation_request=result.delegation_request,
                    metrics={"latency_seconds": monotonic() - started, **result.metrics},
                )
            if result.status != "SUCCEEDED":
                raise RuntimeError(result.error or "provider execution failed")
            Draft202012Validator(capability.output_schema).validate(result.output)
            return PackagedCapabilityResult(
                invocation_id=request.invocation_id,
                status="SUCCEEDED",
                output=result.output,
                metrics={"latency_seconds": monotonic() - started, **result.metrics},
            )
        except Exception as exc:
            return PackagedCapabilityResult(
                invocation_id=request.invocation_id,
                status="FAILED",
                error=str(exc)[:2_000] or type(exc).__name__,
                metrics={"latency_seconds": monotonic() - started},
                failure_category=_failure_category(exc),
            )


def _resolve_capability(request: InvokePackagedCapabilityRequest) -> CapabilitySpec:
    reference = request.capability_ref
    capability = next(
        (
            item
            for item in request.package.capabilities
            if item.id == reference.id and item.version == reference.version
        ),
        None,
    )
    if capability is None:
        raise KeyError(f"package does not contain capability {reference.id}@{reference.version}")
    actual_sha256 = capability.content_sha256 or content_sha256(capability)
    if reference.content_sha256 and actual_sha256 != reference.content_sha256:
        raise PermissionError("capability content hash does not match the release lock")
    return capability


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
