from __future__ import annotations

from typing import ClassVar

import pytest
from agent_contracts import ResourceRefV5
from agent_sdk.registry import RegistryBundleBuilder
from pydantic import BaseModel


class EchoInput(BaseModel):
    value: str


class EchoOutput(BaseModel):
    result: str


class Context:
    workspace_id = "workspace-1"


def _builder() -> RegistryBundleBuilder:
    builder = RegistryBundleBuilder(bundle_id="test.echo", bundle_version=1)

    @builder.capability(
        id="text.echo",
        version=1,
        name="Echo text",
        description="Return the input text",
    )
    class EchoCapability(BaseModel):
        Input: ClassVar[type[BaseModel]] = EchoInput
        Output: ClassVar[type[BaseModel]] = EchoOutput

    capability = builder.bundle().capabilities[0]

    @builder.provider(
        id="text.echo.python",
        version=1,
        kind="FUNCTION",
        implementation_ref="builtin.echo:execute",
        required_executor_kind="python-function",
    )
    async def execute(context: Context, input: EchoInput) -> EchoOutput:
        del context
        return EchoOutput(result=input.value)

    provider = builder.bundle().providers[0]

    @builder.binding(
        id="text.echo.python-binding",
        version=1,
        capability_ref=ResourceRefV5(
            id=capability.id,
            version=capability.version,
            content_sha256=capability.content_sha256,
        ),
        provider_ref=ResourceRefV5(
            id=provider.id,
            version=provider.version,
            content_sha256=provider.content_sha256,
        ),
        allowed_executor_kinds=["python-function"],
    )
    class EchoBinding:
        pass

    return builder


def test_resources_are_separate_immutable_and_hash_addressed() -> None:
    bundle = _builder().bundle()
    capability = bundle.capabilities[0]
    provider = bundle.providers[0]
    binding = bundle.bindings[0]
    assert set(capability.model_dump()).isdisjoint(
        {"provider", "executor_ref", "implementation_ref"}
    )
    assert provider.implementation["entrypoint"] == "builtin.echo:execute"
    assert binding.capability_ref.id == capability.id
    assert len(
        {capability.content_sha256, provider.content_sha256, binding.content_sha256}
    ) == 3
    with pytest.raises(TypeError):
        bundle.implementations["extra"] = bundle.implementations["text.echo.python@1"]


def test_invalid_sdk_declarations_are_rejected() -> None:
    builder = RegistryBundleBuilder(bundle_id="invalid", bundle_version=1)
    with pytest.raises(ValueError, match="Provider implementation"):
        builder.capability(
            id="invalid.capability",
            name="Invalid",
            description="Invalid",
            provider="forbidden",
        )

    with pytest.raises(TypeError, match="async"):

        @builder.provider(
            id="invalid.provider",
            kind="FUNCTION",
            required_executor_kind="python-function",
        )
        def sync_provider(context: Context, input: EchoInput) -> EchoOutput:
            del context
            return EchoOutput(result=input.value)


def test_binding_rejects_unknown_or_stale_refs() -> None:
    builder = RegistryBundleBuilder(bundle_id="invalid", bundle_version=1)
    with pytest.raises(ValueError, match="unknown or stale Capability"):

        @builder.binding(
            id="invalid.binding",
            capability_ref=ResourceRefV5(
                id="missing.capability", version=1, content_sha256="a" * 64
            ),
            provider_ref=ResourceRefV5(
                id="missing.provider", version=1, content_sha256="b" * 64
            ),
            allowed_executor_kinds=["python-function"],
        )
        class InvalidBinding:
            pass
