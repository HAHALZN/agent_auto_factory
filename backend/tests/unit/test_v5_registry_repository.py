from datetime import UTC, datetime
from typing import cast
from uuid import UUID

import pytest
from agent_contracts import (
    CapabilityDefinitionView,
    CapabilityProviderBinding,
    ProviderDefinition,
    ProviderDefinitionView,
    ProviderKind,
    ResourceRefV5,
    resource_content_sha256,
)
from builtin_capabilities.bundle import load_bundle
from builtin_capabilities.runtime_adapters import create_executor_registry
from capability_worker.v5_worker.executor_registry import builtin_provider_executors
from control_api.v5_registry.repositories import V5RegistryRepository
from sqlalchemy.ext.asyncio import AsyncSession

NOW = datetime(2026, 8, 12, tzinfo=UTC)
ACTOR = UUID(int=9)


def _view(model, resource):  # type: ignore[no-untyped-def]
    return model(
        resource=resource,
        status="DRAFT",
        created_by=ACTOR,
        created_at=NOW,
        updated_by=ACTOR,
        updated_at=NOW,
    )


class ReferenceRepository(V5RegistryRepository):
    def __init__(self, capability, provider):  # type: ignore[no-untyped-def]
        super().__init__(cast(AsyncSession, None), workspace_id=UUID(int=1))
        self.capability = capability
        self.provider = provider

    async def version(self, resource_type: str, resource_id: str, version: int):  # type: ignore[no-untyped-def]
        if resource_type == "CAPABILITY":
            assert (resource_id, version) == (
                self.capability.id,
                self.capability.version,
            )
            return _view(CapabilityDefinitionView, self.capability)
        assert resource_type == "PROVIDER"
        assert (resource_id, version) == (self.provider.id, self.provider.version)
        return _view(ProviderDefinitionView, self.provider)


@pytest.mark.asyncio
async def test_binding_requires_exact_refs_executor_kind_and_contract_compatibility() -> None:
    bundle = load_bundle()
    capability = bundle.capabilities[0]
    provider = bundle.providers[0]
    binding = next(
        item
        for item in bundle.bindings
        if item.capability_ref.id == capability.id
    )
    repository = ReferenceRepository(capability, provider)
    await repository._validate_binding(binding)

    wrong_hash = binding.model_copy(
        update={
            "capability_ref": binding.capability_ref.model_copy(
                update={"content_sha256": "f" * 64}
            )
        }
    )
    with pytest.raises(ValueError, match="CONTENT_HASH_MISMATCH"):
        await repository._validate_binding(wrong_hash)

    wrong_schema = binding.model_copy(
        update={
            "compatibility": {
                **binding.compatibility,
                "standard_output_schema": {"type": "object"},
            }
        }
    )
    with pytest.raises(ValueError, match="output contract"):
        await repository._validate_binding(wrong_schema)


def test_agent_provider_requires_allowlist_and_forbids_nested_agents() -> None:
    draft = ProviderDefinition(
        id="provider.agent.reviewer",
        version=1,
        kind=ProviderKind.AGENT,
        implementation={
            "entrypoint": "agent.reviewer",
            "allow_nested_agents": False,
        },
        required_executor_kind="constrained-agent",
        content_sha256="0" * 64,
    )
    provider = draft.model_copy(
        update={"content_sha256": resource_content_sha256(draft)}
    )
    with pytest.raises(ValueError, match="Capability allowlist"):
        V5RegistryRepository._validate_provider(provider)

    valid = provider.model_copy(
        update={
            "implementation": {
                **provider.implementation,
                "capability_allowlist": ["literature.search"],
            }
        }
    )
    V5RegistryRepository._validate_provider(valid)
    nested = valid.model_copy(
        update={"implementation": {**valid.implementation, "allow_nested_agents": True}}
    )
    with pytest.raises(ValueError, match="nested"):
        V5RegistryRepository._validate_provider(nested)


def test_builtin_bundle_has_32_independent_complete_deployment_closures() -> None:
    bundle = load_bundle()
    executors = builtin_provider_executors(create_executor_registry())
    assert len(bundle.capabilities) == len(bundle.providers) == len(bundle.bindings) == 32
    assert all("provider" not in item.model_dump() for item in bundle.capabilities)
    capability_refs = {
        (item.id, item.version, item.content_sha256) for item in bundle.capabilities
    }
    provider_refs = {
        (item.id, item.version, item.content_sha256) for item in bundle.providers
    }
    assert {
        (item.capability_ref.id, item.capability_ref.version, item.capability_ref.content_sha256)
        for item in bundle.bindings
    } == capability_refs
    assert {
        (item.provider_ref.id, item.provider_ref.version, item.provider_ref.content_sha256)
        for item in bundle.bindings
    } == provider_refs
    for provider in bundle.providers:
        entrypoint = provider.implementation["entrypoint"]
        assert any(
            executor.kind == provider.required_executor_kind
            and provider.kind in executor.supported_provider_kinds
            and entrypoint in executor.deployment_allowlist
            for executor in executors
        )


def test_same_capability_can_bind_multiple_providers_without_changing_capability() -> None:
    bundle = load_bundle()
    capability = bundle.capabilities[0]
    original = bundle.providers[0]
    alternate_draft = original.model_copy(
        update={"id": f"{original.id}.alternate", "content_sha256": "0" * 64}
    )
    alternate = alternate_draft.model_copy(
        update={"content_sha256": resource_content_sha256(alternate_draft)}
    )
    binding_draft = CapabilityProviderBinding(
        id=f"binding.{capability.id}.alternate",
        version=1,
        capability_ref=ResourceRefV5(
            id=capability.id,
            version=capability.version,
            content_sha256=capability.content_sha256,
        ),
        provider_ref=ResourceRefV5(
            id=alternate.id,
            version=alternate.version,
            content_sha256=alternate.content_sha256,
        ),
        compatibility={
            "mode": "EXACT",
            "input_schema": capability.semantic_input_schema,
            "standard_output_schema": capability.semantic_output_schema,
        },
        allowed_executor_kinds=[alternate.required_executor_kind],
        content_sha256="0" * 64,
    )
    binding = binding_draft.model_copy(
        update={"content_sha256": resource_content_sha256(binding_draft)}
    )
    assert binding.capability_ref.content_sha256 == capability.content_sha256
    assert binding.provider_ref != bundle.bindings[0].provider_ref
