from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from agent_contracts import (
    LockedProviderExecutionRequest,
    LockedProviderExecutionResult,
    ProviderExecutor,
    ProviderKind,
    ResourceRefV5,
    content_sha256,
    resource_content_sha256,
)
from agent_sdk.registry import DeployedProviderExecutorRegistry
from builtin_capabilities.runtime_adapters import ExecutorRegistry


@dataclass(frozen=True)
class BuiltinLockedExecutor:
    definition: ProviderExecutor
    bindings: ExecutorRegistry

    @property
    def ref(self) -> ResourceRefV5:
        return ResourceRefV5(
            id=self.definition.id,
            version=self.definition.version,
            content_sha256=self.definition.content_sha256,
        )

    @property
    def provider_kinds(self) -> frozenset[ProviderKind]:
        return frozenset(self.definition.supported_provider_kinds)

    async def execute(
        self, request: LockedProviderExecutionRequest
    ) -> LockedProviderExecutionResult:
        entrypoint = request.provider.implementation.get("entrypoint")
        if (
            not isinstance(entrypoint, str)
            or entrypoint not in self.definition.deployment_allowlist
        ):
            raise PermissionError("Provider implementation is not deployment-approved")
        output = await self.bindings.require(entrypoint)(request.input)
        if not isinstance(output, dict):
            raise TypeError("Provider Executor returned a non-object output")
        result = LockedProviderExecutionResult.model_construct(
            invocation_id=request.invocation_id,
            idempotency_key=request.idempotency_key,
            status="SUCCEEDED",
            output=output,
            output_sha256=content_sha256(output),
            metrics={},
            completed_at=datetime.now(UTC),
            result_sha256="0" * 64,
        )
        return LockedProviderExecutionResult.model_validate(
            result.model_copy(
                update={"result_sha256": resource_content_sha256(result)}
            ).model_dump(mode="json")
        )


def create_locked_executor_registry(
    bindings: ExecutorRegistry,
) -> DeployedProviderExecutorRegistry:
    definitions = builtin_provider_executors(bindings)
    registry = DeployedProviderExecutorRegistry(
        [
            ResourceRefV5(
                id=item.id,
                version=item.version,
                content_sha256=item.content_sha256,
            )
            for item in definitions
        ]
    )
    for definition in definitions:
        registry.register(BuiltinLockedExecutor(definition=definition, bindings=bindings))
    return registry


def builtin_provider_executors(bindings: ExecutorRegistry) -> tuple[ProviderExecutor, ...]:
    return (
        _definition(
            "executor.python-function",
            "python-function",
            [ProviderKind.FUNCTION],
            sorted(bindings.identifiers()),
        ),
        _definition(
            "executor.governed-http",
            "governed-http",
            [ProviderKind.HTTP],
            sorted(bindings.identifiers()),
        ),
        _definition(
            "executor.model-gateway",
            "model-gateway",
            [ProviderKind.MODEL],
            sorted(bindings.identifiers()),
        ),
        _definition(
            "executor.constrained-agent",
            "constrained-agent",
            [ProviderKind.AGENT],
            sorted(bindings.identifiers()),
        ),
    )


def _definition(
    identifier: str,
    kind: str,
    provider_kinds: list[ProviderKind],
    allowlist: list[str],
) -> ProviderExecutor:
    definition = ProviderExecutor(
        id=identifier,
        version=1,
        kind=kind,
        supported_provider_kinds=provider_kinds,
        config_sha256=content_sha256({"kind": kind, "allowlist": allowlist}),
        artifact_sha256=content_sha256({"executor": identifier, "version": 1}),
        deployment_allowlist=allowlist or ["disabled:no-bindings"],
        content_sha256="0" * 64,
    )
    return definition.model_copy(
        update={"content_sha256": resource_content_sha256(definition)}
    )
