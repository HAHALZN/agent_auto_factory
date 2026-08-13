from __future__ import annotations

from collections.abc import Iterable
from importlib.metadata import entry_points
from typing import Protocol

from agent_contracts import (
    LockedProviderExecutionRequest,
    LockedProviderExecutionResult,
    ProviderKind,
    ResourceRefV5,
)


class DeployedProviderExecutor(Protocol):
    @property
    def ref(self) -> ResourceRefV5: ...

    @property
    def provider_kinds(self) -> frozenset[ProviderKind]: ...

    async def execute(
        self, request: LockedProviderExecutionRequest
    ) -> LockedProviderExecutionResult: ...


class DeployedProviderExecutorRegistry:
    def __init__(self, allowed_refs: Iterable[ResourceRefV5]) -> None:
        self._allowed = {_key(ref) for ref in allowed_refs}
        self._executors: dict[tuple[str, int, str], DeployedProviderExecutor] = {}

    def register(self, executor: DeployedProviderExecutor) -> None:
        key = _key(executor.ref)
        if key not in self._allowed:
            raise PermissionError("Provider Executor is not deployment-approved")
        if key in self._executors:
            raise ValueError("duplicate deployed Provider Executor")
        self._executors[key] = executor

    def require(
        self, request: LockedProviderExecutionRequest
    ) -> DeployedProviderExecutor:
        executor = self._executors.get(_key(request.candidate.executor_ref))
        if executor is None:
            raise LookupError("Snapshot-locked Provider Executor is not deployed")
        if request.provider.kind not in executor.provider_kinds:
            raise ValueError("deployed Executor does not support locked Provider kind")
        return executor


def load_provider_executors_v5(
    allowed_refs: Iterable[ResourceRefV5],
) -> DeployedProviderExecutorRegistry:
    registry = DeployedProviderExecutorRegistry(allowed_refs)
    for point in entry_points(group="agent_factory.provider_executors"):
        loaded = point.load()
        executors = loaded() if callable(loaded) else loaded
        for executor in executors if isinstance(executors, (tuple, list)) else (executors,):
            registry.register(executor)
    return registry


def _key(ref: ResourceRefV5) -> tuple[str, int, str]:
    return ref.id, ref.version, ref.content_sha256
