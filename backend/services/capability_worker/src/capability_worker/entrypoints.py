"""Deployment-owned entry points; capability Bundles cannot register these."""

from __future__ import annotations

from agent_sdk.settings import get_settings
from builtin_capabilities.sdk import ProviderExecutor

from capability_worker.executor_factory import create_deployment_provider_executor_registry


def provider_executors() -> tuple[ProviderExecutor, ...]:
    """Return only executors approved by this worker deployment."""
    registry = create_deployment_provider_executor_registry(get_settings())
    return registry.registered()
