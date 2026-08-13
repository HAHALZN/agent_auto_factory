from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from importlib.metadata import entry_points
from types import MappingProxyType
from typing import Any, Protocol, get_type_hints

from agent_contracts import (
    CapabilityDefinition,
    CapabilityProviderBinding,
    ProviderDefinition,
    ProviderKind,
    ResourceRefV5,
    content_sha256,
    resource_content_sha256,
)
from pydantic import BaseModel, TypeAdapter


class ProviderContext(Protocol):
    workspace_id: str


ProviderCallable = Callable[[ProviderContext, BaseModel], Awaitable[BaseModel]]


@dataclass(frozen=True)
class RegistryBundle:
    bundle_id: str
    bundle_version: int
    capabilities: tuple[CapabilityDefinition, ...]
    providers: tuple[ProviderDefinition, ...]
    bindings: tuple[CapabilityProviderBinding, ...]
    implementations: MappingProxyType[str, ProviderCallable]
    bundle_hash: str


class RegistryBundleBuilder:
    def __init__(self, *, bundle_id: str, bundle_version: int) -> None:
        self.bundle_id = bundle_id
        self.bundle_version = bundle_version
        self._capabilities: dict[tuple[str, int], CapabilityDefinition] = {}
        self._providers: dict[tuple[str, int], ProviderDefinition] = {}
        self._bindings: dict[tuple[str, int], CapabilityProviderBinding] = {}
        self._implementations: dict[str, ProviderCallable] = {}

    def capability(self, **metadata: object) -> Callable[[type[BaseModel]], type[BaseModel]]:
        forbidden = {"provider", "executor_ref", "implementation", "implementation_ref"}
        if forbidden.intersection(metadata):
            raise ValueError("Capability metadata cannot contain Provider implementation fields")

        def decorate(declaration: type[BaseModel]) -> type[BaseModel]:
            input_type = getattr(declaration, "Input", None)
            output_type = getattr(declaration, "Output", None)
            _require_model(input_type, "Capability Input")
            _require_model(output_type, "Capability Output")
            definition = CapabilityDefinition(
                id=str(metadata["id"]),
                version=_integer(metadata.get("version", self.bundle_version), "version"),
                name=str(metadata["name"]),
                description=str(metadata["description"]),
                semantic_input_schema=TypeAdapter(input_type).json_schema(),
                semantic_output_schema=TypeAdapter(output_type).json_schema(),
                constraints=cast_dict(metadata.get("constraints", {})),
                content_sha256="0" * 64,
            )
            definition = definition.model_copy(
                update={"content_sha256": resource_content_sha256(definition)}
            )
            self._insert(self._capabilities, definition, "Capability")
            return declaration

        return decorate

    def provider(self, **metadata: object) -> Callable[[ProviderCallable], ProviderCallable]:
        def decorate(function: ProviderCallable) -> ProviderCallable:
            if not inspect.iscoroutinefunction(function):
                raise TypeError("Provider implementation must be async")
            signature = inspect.signature(function)
            parameters = list(signature.parameters.values())
            if len(parameters) != 2:
                raise TypeError("Provider must accept exactly (context, input)")
            hints = get_type_hints(function)
            input_type = hints.get(parameters[1].name)
            output_type = hints.get("return")
            _require_model(input_type, "Provider input")
            _require_model(output_type, "Provider output")
            provider_id = str(metadata["id"])
            version = _integer(metadata.get("version", self.bundle_version), "version")
            entrypoint = str(
                metadata.get(
                    "implementation_ref",
                    f"{function.__module__}:{function.__qualname__}",
                )
            )
            definition = ProviderDefinition(
                id=provider_id,
                version=version,
                kind=ProviderKind(str(metadata["kind"])),
                implementation={
                    "entrypoint": entrypoint,
                    "input_schema": TypeAdapter(input_type).json_schema(),
                    "output_schema": TypeAdapter(output_type).json_schema(),
                },
                required_executor_kind=str(metadata["required_executor_kind"]),
                content_sha256="0" * 64,
            )
            definition = definition.model_copy(
                update={"content_sha256": resource_content_sha256(definition)}
            )
            self._insert(self._providers, definition, "Provider")
            self._implementations[f"{provider_id}@{version}"] = function
            return function

        return decorate

    def binding(self, **metadata: object) -> Callable[[object], object]:
        def decorate(declaration: object) -> object:
            capability_ref = ResourceRefV5.model_validate(metadata["capability_ref"])
            provider_ref = ResourceRefV5.model_validate(metadata["provider_ref"])
            self._require_ref(self._capabilities, capability_ref, "Capability")
            self._require_ref(self._providers, provider_ref, "Provider")
            definition = CapabilityProviderBinding(
                id=str(metadata["id"]),
                version=_integer(metadata.get("version", self.bundle_version), "version"),
                capability_ref=capability_ref,
                provider_ref=provider_ref,
                input_adapter_ref=metadata.get("input_adapter_ref"),
                output_adapter_ref=metadata.get("output_adapter_ref"),
                compatibility=cast_dict(metadata.get("compatibility", {"mode": "EXACT"})),
                allowed_executor_kinds=_string_list(metadata["allowed_executor_kinds"]),
                content_sha256="0" * 64,
            )
            definition = definition.model_copy(
                update={"content_sha256": resource_content_sha256(definition)}
            )
            self._insert(self._bindings, definition, "Binding")
            return declaration

        return decorate

    def bundle(self) -> RegistryBundle:
        capabilities = tuple(self._capabilities.values())
        providers = tuple(self._providers.values())
        bindings = tuple(self._bindings.values())
        digest = content_sha256(
            {
                "bundle_id": self.bundle_id,
                "bundle_version": self.bundle_version,
                "capabilities": [item.model_dump(mode="json") for item in capabilities],
                "providers": [item.model_dump(mode="json") for item in providers],
                "bindings": [item.model_dump(mode="json") for item in bindings],
                "human_provider_templates": [],
            }
        )
        return RegistryBundle(
            bundle_id=self.bundle_id,
            bundle_version=self.bundle_version,
            capabilities=capabilities,
            providers=providers,
            bindings=bindings,
            implementations=MappingProxyType(dict(self._implementations)),
            bundle_hash=digest,
        )

    @staticmethod
    def _insert(store: dict[tuple[str, int], Any], resource: Any, label: str) -> None:
        key = (resource.id, resource.version)
        if key in store:
            raise ValueError(f"duplicate {label}: {resource.id}@{resource.version}")
        store[key] = resource

    @staticmethod
    def _require_ref(
        store: dict[tuple[str, int], Any], ref: ResourceRefV5, label: str
    ) -> None:
        resource = store.get((ref.id, ref.version))
        if resource is None or resource.content_sha256 != ref.content_sha256:
            raise ValueError(f"Binding references an unknown or stale {label}")


def load_registry_bundles() -> tuple[RegistryBundle, ...]:
    bundles: list[RegistryBundle] = []
    identities: set[tuple[str, int]] = set()
    for point in entry_points(group="agent_factory.registry_bundles"):
        loaded = point.load()
        bundle = loaded() if callable(loaded) else loaded
        if not isinstance(bundle, RegistryBundle):
            raise TypeError(f"{point.name} did not return RegistryBundle")
        identity = (bundle.bundle_id, bundle.bundle_version)
        if identity in identities:
            raise ValueError(f"duplicate Registry Bundle: {identity}")
        identities.add(identity)
        bundles.append(bundle)
    return tuple(bundles)


def _require_model(value: object, label: str) -> None:
    if not isinstance(value, type) or not issubclass(value, BaseModel):
        raise TypeError(f"{label} must be a Pydantic model")


def cast_dict(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise TypeError("Registry metadata object must be a dict")
    return dict(value)


def _integer(value: object, label: str) -> int:
    if not isinstance(value, int):
        raise TypeError(f"{label} must be an integer")
    return value


def _string_list(value: object) -> list[str]:
    if not isinstance(value, (list, tuple)) or not all(
        isinstance(item, str) for item in value
    ):
        raise TypeError("allowed_executor_kinds must be a string list")
    return list(value)
