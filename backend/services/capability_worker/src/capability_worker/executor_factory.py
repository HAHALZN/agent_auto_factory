from __future__ import annotations

from dataclasses import dataclass

from agent_contracts import ProviderKind
from agent_sdk.settings import Settings
from builtin_capabilities.model_resources import DEFAULT_MODEL_PROFILE
from builtin_capabilities.runtime_adapters import ExecutorRegistry, create_executor_registry
from builtin_capabilities.sdk import ProviderExecutorRegistry
from model_gateway import ModelGateway
from pydantic import SecretStr

from capability_worker.providers import BuiltinBoundExecutor, builtin_executor_ref


@dataclass(frozen=True)
class DeploymentSecretResolver:
    reference: str
    value: SecretStr

    async def resolve(self, reference: str) -> str:
        if reference != self.reference:
            raise PermissionError("model profile requested an undeclared deployment secret")
        return self.value.get_secret_value()


def create_deployment_executor_registry(settings: Settings) -> ExecutorRegistry:
    base_url = settings.llm_base_url.strip()
    model = settings.llm_model.strip()
    api_key = settings.llm_api_key
    if not base_url or not model or not api_key.get_secret_value():
        return create_executor_registry()

    profile = DEFAULT_MODEL_PROFILE.model_copy(
        update={
            "base_url": base_url,
            "model": model,
            "timeout_seconds": float(settings.llm_timeout_seconds),
        }
    )
    gateway = ModelGateway(
        DeploymentSecretResolver(
            reference=profile.api_key_secret_ref,
            value=api_key,
        )
    )
    return create_executor_registry(model_gateway=gateway, model_profile=profile)


def create_deployment_provider_executor_registry(settings: Settings) -> ProviderExecutorRegistry:
    """Register deployment-approved executors by exact version/hash reference."""
    bindings = create_deployment_executor_registry(settings)
    refs = [
        builtin_executor_ref("python.async"),
        builtin_executor_ref("http.governed"),
        builtin_executor_ref("model.gateway"),
        builtin_executor_ref("agent.constrained"),
    ]
    registry = ProviderExecutorRegistry(refs)
    for kind, ref in (
        (ProviderKind.FUNCTION, refs[0]),
        (ProviderKind.HTTP, refs[1]),
        (ProviderKind.MODEL, refs[2]),
        (ProviderKind.AGENT, refs[3]),
    ):
        registry.register(BuiltinBoundExecutor(kind=kind, ref=ref, bindings=bindings))
    return registry
