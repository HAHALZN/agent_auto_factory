"""Independent V5 Registry Bundle for the 32 reviewed builtin capabilities."""

from __future__ import annotations

from types import MappingProxyType
from typing import Any, cast

from agent_contracts import (
    CapabilityDefinition,
    CapabilityProviderBinding,
    ProviderDefinition,
    ProviderKind,
    ResourceRefV5,
    content_sha256,
    resource_content_sha256,
)
from agent_sdk.registry import RegistryBundle

from builtin_capabilities.definitions import builtin_definitions
from builtin_capabilities.implementations import implementations

_HTTP = frozenset(
    {
        "literature.pubmed-search",
        "literature.pubmed-fetch-metadata",
        "literature.oa-resolve",
        "literature.oa-download",
    }
)
_MODEL = frozenset(
    {
        "llm.structured-generate",
        "paper.chunk-understand",
        "paper.section-analyze",
        "paper.section-synthesize",
        "paper.relation-analyze",
        "paper.knowledge-build",
        "paper.synthesize",
    }
)
_EXECUTOR_KIND = {
    ProviderKind.FUNCTION: "python-function",
    ProviderKind.HTTP: "governed-http",
    ProviderKind.MODEL: "model-gateway",
}


def load_bundle() -> RegistryBundle:
    capabilities: list[CapabilityDefinition] = []
    providers: list[ProviderDefinition] = []
    registry_bindings: list[CapabilityProviderBinding] = []
    deployed_implementations = implementations()
    for manifest in builtin_definitions():
        capability = _capability(manifest)
        provider = _provider(manifest.id, manifest.executor_ref)
        binding = _binding(capability, provider)
        if manifest.id not in deployed_implementations:
            raise ValueError(f"builtin Provider implementation is missing: {manifest.id}")
        capabilities.append(capability)
        providers.append(provider)
        registry_bindings.append(binding)
    digest = content_sha256(
        {
            "bundle_id": "builtin.capabilities",
            "bundle_version": 1,
            "capabilities": [item.model_dump(mode="json") for item in capabilities],
            "providers": [item.model_dump(mode="json") for item in providers],
            "bindings": [item.model_dump(mode="json") for item in registry_bindings],
            "human_provider_templates": [],
        }
    )
    return RegistryBundle(
        bundle_id="builtin.capabilities",
        bundle_version=1,
        capabilities=tuple(capabilities),
        providers=tuple(providers),
        bindings=tuple(registry_bindings),
        implementations=MappingProxyType(
            {
                f"provider.{identifier}@1": cast(Any, implementation)
                for identifier, implementation in deployed_implementations.items()
            }
        ),
        bundle_hash=digest,
    )


def _capability(manifest: Any) -> CapabilityDefinition:
    definition = CapabilityDefinition(
        id=manifest.id,
        version=1,
        name=manifest.display_name,
        description=manifest.description,
        semantic_input_schema=manifest.input_schema,
        semantic_output_schema=manifest.output_schema,
        constraints={
            "semantics": sorted(
                {
                    manifest.display_name,
                    manifest.description,
                    *manifest.tags,
                    *manifest.provides,
                }
            ),
            "requires": manifest.requires,
            "provides": manifest.provides,
            "idempotency": manifest.idempotency,
        },
        content_sha256="0" * 64,
    )
    return definition.model_copy(
        update={"content_sha256": resource_content_sha256(definition)}
    )


def _provider(capability_id: str, entrypoint: str) -> ProviderDefinition:
    kind = (
        ProviderKind.HTTP
        if capability_id in _HTTP
        else ProviderKind.MODEL
        if capability_id in _MODEL
        else ProviderKind.FUNCTION
    )
    definition = ProviderDefinition(
        id=f"provider.{capability_id}",
        version=1,
        kind=kind,
        implementation={
            "entrypoint": entrypoint,
            "external_transfer": kind in {ProviderKind.HTTP, ProviderKind.MODEL},
            "allow_nested_agents": False,
        },
        required_executor_kind=_EXECUTOR_KIND[kind],
        content_sha256="0" * 64,
    )
    return definition.model_copy(
        update={"content_sha256": resource_content_sha256(definition)}
    )


def _binding(
    capability: CapabilityDefinition, provider: ProviderDefinition
) -> CapabilityProviderBinding:
    definition = CapabilityProviderBinding(
        id=f"binding.{capability.id}.{provider.kind.value.casefold()}",
        version=1,
        capability_ref=_ref(capability),
        provider_ref=_ref(provider),
        compatibility={
            "mode": "EXACT",
            "input_schema": capability.semantic_input_schema,
            "standard_output_schema": capability.semantic_output_schema,
        },
        allowed_executor_kinds=[provider.required_executor_kind],
        content_sha256="0" * 64,
    )
    return definition.model_copy(
        update={"content_sha256": resource_content_sha256(definition)}
    )


def _ref(resource: CapabilityDefinition | ProviderDefinition) -> ResourceRefV5:
    return ResourceRefV5(
        id=resource.id,
        version=resource.version,
        content_sha256=resource.content_sha256,
    )
