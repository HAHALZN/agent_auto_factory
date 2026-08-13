"""Deployment-owned V5 Executor entry points; Bundles cannot register these."""

from __future__ import annotations

from agent_sdk.settings import get_settings
from builtin_capabilities.runtime_adapters import create_executor_registry

from capability_worker.executor_factory import create_deployment_executor_registry
from capability_worker.v5_worker.executor_registry import (
    BuiltinLockedExecutor,
    builtin_provider_executors,
)


def provider_executors() -> tuple[BuiltinLockedExecutor, ...]:
    """Return only V5 Executors approved by this worker deployment."""
    settings = get_settings()
    bindings = create_deployment_executor_registry(settings)
    if not bindings.identifiers():
        bindings = create_executor_registry()
    return tuple(
        BuiltinLockedExecutor(definition=definition, bindings=bindings)
        for definition in builtin_provider_executors(bindings)
    )
