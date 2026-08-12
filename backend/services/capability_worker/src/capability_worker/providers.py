from __future__ import annotations

from dataclasses import dataclass

from agent_contracts import (
    ProviderExecutionRequest,
    ProviderExecutionResult,
    ProviderKind,
    VersionedResourceRef,
)
from builtin_capabilities.runtime_adapters import ExecutorRegistry


@dataclass(frozen=True)
class BuiltinBoundExecutor:
    """Deployment-owned executor adapter for one exact Provider reference.

    Bindings are part of a signed capability bundle; capabilities never load
    arbitrary modules or register an executor themselves.
    """

    kind: ProviderKind
    ref: VersionedResourceRef
    bindings: ExecutorRegistry

    async def execute(self, request: ProviderExecutionRequest) -> ProviderExecutionResult:
        provider = request.provider
        binding_ref = getattr(provider, "binding_ref", request.capability_ref.id)
        output = await self.bindings.require(binding_ref)(request.input)
        if not isinstance(output, dict):
            raise TypeError("provider binding returned a non-object result")
        directive = output.get("_execution")
        if isinstance(directive, dict) and directive.get("type") == "DELEGATION_REQUIRED":
            return ProviderExecutionResult(
                status="DELEGATION_REQUIRED",
                output={key: value for key, value in output.items() if key != "_execution"},
                delegation_request=directive.get("human_task")
                if isinstance(directive.get("human_task"), dict)
                else None,
            )
        return ProviderExecutionResult(status="SUCCEEDED", output=output)


def builtin_executor_ref(identifier: str) -> VersionedResourceRef:
    from agent_contracts import content_sha256

    value = f"{identifier}@1.0.0"
    return VersionedResourceRef(
        id=identifier, version="1.0.0", content_sha256=content_sha256({"executor": value})
    )
