"""Deterministic Provider mapping for the immutable builtin Bundle."""

from __future__ import annotations

from agent_contracts import (
    AutomatedProviderSpec,
    FunctionProviderSpec,
    HttpProviderSpec,
    ModelProviderSpec,
    ProviderBudget,
    VersionedResourceRef,
    content_sha256,
)

from builtin_capabilities.authoring import BuiltinCapabilityDefinition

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


def _executor(identifier: str) -> VersionedResourceRef:
    value = f"{identifier}@1.0.0"
    return VersionedResourceRef(
        id=identifier, version="1.0.0", content_sha256=content_sha256({"executor": value})
    )


def provider_for(manifest: BuiltinCapabilityDefinition) -> AutomatedProviderSpec:
    budget = ProviderBudget(timeout_seconds=manifest.timeout_seconds)
    if manifest.id in _HTTP:
        return HttpProviderSpec(
            executor_ref=_executor("http.governed"),
            endpoint_ref=VersionedResourceRef(
                id="endpoint.ncbi",
                version="1.0.0",
                content_sha256=content_sha256({"endpoint": "ncbi"}),
            ),
            path_template="/",
            budget=budget,
        )
    if manifest.id in _MODEL:
        return ModelProviderSpec(
            executor_ref=_executor("model.gateway"),
            prompt_ref=VersionedResourceRef(
                id=f"prompt.{manifest.id}",
                version="1.0.0",
                content_sha256=content_sha256({"prompt": manifest.id}),
            ),
            model_slot="builtin.paper",
            budget=budget,
        )
    return FunctionProviderSpec(
        executor_ref=_executor("python.async"),
        binding_ref=manifest.executor_ref,
        idempotency=manifest.idempotency,
        budget=budget,
    )
