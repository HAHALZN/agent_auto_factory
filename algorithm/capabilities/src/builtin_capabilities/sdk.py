"""Small, package-scoped authoring SDK for published capability bundles.

There is intentionally no process global registry.  A bundle author creates a
registry, decorates definitions owned by that package, and returns its frozen
bundle from the ``agent_factory.capability_bundles`` entry point.
"""

from __future__ import annotations

import hashlib
import inspect
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from importlib.metadata import entry_points
from typing import Any, Generic, Protocol, TypeVar, get_type_hints

from agent_contracts import (
    AgentProviderSpec,
    AutomatedProviderSpec,
    CapabilityPlanningSpec,
    CapabilityRiskProfile,
    CapabilitySpec,
    FunctionProviderSpec,
    HttpProviderSpec,
    ModelProviderSpec,
    ProviderExecutionRequest,
    ProviderExecutionResult,
    ProviderKind,
    VersionedResourceRef,
    content_sha256,
)
from pydantic import BaseModel, TypeAdapter

InputT = TypeVar("InputT", bound=BaseModel)
OutputT = TypeVar("OutputT", bound=BaseModel)


class BaseAgent(Generic[InputT, OutputT]):
    """Constrained agents cannot replace the scheduler-owned execution loop."""

    async def plan(self, context: Any, input: InputT) -> OutputT:  # pragma: no cover - author hook
        raise NotImplementedError

    async def execute(self, context: Any, input: InputT) -> OutputT:
        return await self.plan(context, input)


@dataclass(frozen=True)
class CapabilityBundle:
    package_id: str
    package_version: str
    capabilities: tuple[CapabilitySpec, ...]
    bindings: dict[str, Callable[..., Awaitable[Any]] | type[BaseAgent[Any, Any]]]
    content_sha256: str


class ProviderExecutor(Protocol):
    @property
    def kind(self) -> ProviderKind: ...

    @property
    def ref(self) -> VersionedResourceRef: ...

    async def execute(self, request: ProviderExecutionRequest) -> ProviderExecutionResult: ...


class ProviderExecutorRegistry:
    def __init__(self, allowed_refs: Iterable[VersionedResourceRef]) -> None:
        self._allowed = {(x.id, x.version, x.content_sha256) for x in allowed_refs}
        self._executors: dict[tuple[str, str, str], ProviderExecutor] = {}

    def register(self, executor: ProviderExecutor) -> None:
        key = (executor.ref.id, executor.ref.version, executor.ref.content_sha256)
        if key not in self._allowed:
            raise PermissionError(
                f"executor {executor.ref.id}@{executor.ref.version} is not deployed"
            )
        if key in self._executors:
            raise ValueError(
                f"duplicate executor registration: {executor.ref.id}@{executor.ref.version}"
            )
        self._executors[key] = executor

    def require(self, provider: AutomatedProviderSpec) -> ProviderExecutor:
        key = (
            provider.executor_ref.id,
            provider.executor_ref.version,
            provider.executor_ref.content_sha256,
        )
        executor = self._executors.get(key)
        if executor is None:
            raise LookupError("provider executor is not deployed or hash-locked")
        if executor.kind != provider.kind:
            raise ValueError("provider executor kind does not match provider kind")
        return executor

    def registered(self) -> tuple[ProviderExecutor, ...]:
        return tuple(self._executors.values())


def load_provider_executors(
    allowed_refs: Iterable[VersionedResourceRef],
) -> ProviderExecutorRegistry:
    registry = ProviderExecutorRegistry(allowed_refs)
    for point in entry_points(group="agent_factory.provider_executors"):
        factory = point.load()
        loaded = factory() if callable(factory) else factory
        executors = loaded if isinstance(loaded, (tuple, list)) else (loaded,)
        for executor in executors:
            registry.register(executor)
    return registry


def load_capability_bundles() -> tuple[CapabilityBundle, ...]:
    loaded: list[CapabilityBundle] = []
    identities: set[tuple[str, str]] = set()
    capability_versions: set[tuple[str, str]] = set()
    for point in entry_points(group="agent_factory.capability_bundles"):
        factory = point.load()
        bundle = factory() if callable(factory) else factory
        if not isinstance(bundle, CapabilityBundle):
            raise TypeError(f"{point.name} did not return CapabilityBundle")
        identity = (bundle.package_id, bundle.package_version)
        if identity in identities:
            raise ValueError(f"duplicate capability bundle: {identity[0]}@{identity[1]}")
        expected = _bundle_hash(bundle.package_id, bundle.package_version, bundle.capabilities)
        if bundle.content_sha256 != expected:
            raise ValueError(f"capability bundle hash mismatch: {point.name}")
        identities.add(identity)
        for capability in bundle.capabilities:
            key = (capability.id, capability.version)
            if key in capability_versions:
                raise ValueError(f"duplicate capability: {capability.id}@{capability.version}")
            capability_versions.add(key)
        loaded.append(bundle)
    return tuple(loaded)


class CapabilityRegistry:
    def __init__(self, *, package_id: str, package_version: str) -> None:
        self.package_id = package_id
        self.package_version = package_version
        self._definitions: dict[tuple[str, str], CapabilitySpec] = {}
        self._bindings: dict[str, Callable[..., Awaitable[Any]] | type[BaseAgent[Any, Any]]] = {}

    def function(
        self, **metadata: Any
    ) -> Callable[[Callable[..., Awaitable[Any]]], Callable[..., Awaitable[Any]]]:
        return self._register_callable(FunctionProviderSpec, metadata)

    def http(
        self, **metadata: Any
    ) -> Callable[[Callable[..., Awaitable[Any]]], Callable[..., Awaitable[Any]]]:
        return self._register_callable(HttpProviderSpec, metadata)

    def model(
        self, **metadata: Any
    ) -> Callable[[Callable[..., Awaitable[Any]]], Callable[..., Awaitable[Any]]]:
        return self._register_callable(ModelProviderSpec, metadata)

    def agent(
        self, **metadata: Any
    ) -> Callable[[type[BaseAgent[Any, Any]]], type[BaseAgent[Any, Any]]]:
        def decorate(cls: type[BaseAgent[Any, Any]]) -> type[BaseAgent[Any, Any]]:
            if not issubclass(cls, BaseAgent) or cls.execute is not BaseAgent.execute:
                raise TypeError("agent must inherit BaseAgent and cannot override execute")
            hints = get_type_hints(cls.plan)
            input_type = hints.get("input")
            output_type = hints.get("return")
            self._add(cls.__name__, cls, input_type, output_type, AgentProviderSpec, metadata)
            return cls

        return decorate

    def bundle(self) -> CapabilityBundle:
        capabilities = tuple(self._definitions.values())
        return CapabilityBundle(
            package_id=self.package_id,
            package_version=self.package_version,
            capabilities=capabilities,
            bindings=dict(self._bindings),
            content_sha256=_bundle_hash(self.package_id, self.package_version, capabilities),
        )

    def _register_callable(
        self, provider_type: type[Any], metadata: dict[str, Any]
    ) -> Callable[[Callable[..., Awaitable[Any]]], Callable[..., Awaitable[Any]]]:
        def decorate(function: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
            if not inspect.iscoroutinefunction(function):
                raise TypeError("function, http and model capabilities must be async")
            params = list(inspect.signature(function).parameters.values())
            if len(params) != 2:
                raise TypeError("capability callable must accept context and a Pydantic input")
            hints = get_type_hints(function)
            self._add(
                function.__name__,
                function,
                hints.get(params[1].name),
                hints.get("return"),
                provider_type,
                metadata,
            )
            return function

        return decorate

    def _add(
        self,
        default_id: str,
        binding: Any,
        input_type: object,
        output_type: object,
        provider_type: type[Any],
        metadata: dict[str, Any],
    ) -> None:
        if not isinstance(input_type, type) or not issubclass(input_type, BaseModel):
            raise TypeError("capability input must be a Pydantic model")
        if not isinstance(output_type, type) or not issubclass(output_type, BaseModel):
            raise TypeError("capability output must be a Pydantic model")
        raw = dict(metadata)
        capability_id = raw.pop("id", default_id.replace("_", "."))
        version = raw.pop("version", self.package_version)
        planning = raw.pop("planning", CapabilityPlanningSpec())
        risk = raw.pop("risk", CapabilityRiskProfile(side_effect="none"))
        executor_ref = _resource_ref(raw.pop("executor_ref"))
        if provider_type is FunctionProviderSpec:
            raw.setdefault("binding_ref", f"{binding.__module__}:{binding.__qualname__}")
        provider = provider_type(executor_ref=executor_ref, **raw)
        spec = CapabilitySpec(
            id=capability_id,
            version=version,
            status="stable",
            package_id=self.package_id,
            input_schema=TypeAdapter(input_type).json_schema(),
            output_schema=TypeAdapter(output_type).json_schema(),
            planning=planning,
            risk=risk,
            provider=provider,
        )
        key = (spec.id, spec.version)
        if key in self._definitions:
            raise ValueError(f"duplicate capability registration: {spec.id}@{spec.version}")
        self._definitions[key] = spec.model_copy(update={"content_sha256": content_sha256(spec)})
        self._bindings[spec.id] = binding


def _resource_ref(value: object) -> VersionedResourceRef:
    if isinstance(value, VersionedResourceRef):
        return value
    if not isinstance(value, str) or "@" not in value:
        raise ValueError("executor_ref must be a versioned reference such as python.async@1.0.0")
    identifier, version = value.rsplit("@", 1)
    return VersionedResourceRef(
        id=identifier, version=version, content_sha256=hashlib.sha256(value.encode()).hexdigest()
    )


def _bundle_hash(
    package_id: str, package_version: str, capabilities: tuple[CapabilitySpec, ...]
) -> str:
    return content_sha256(
        {
            "package_id": package_id,
            "package_version": package_version,
            "capabilities": [x.model_dump(mode="json") for x in capabilities],
        }
    )


class HumanTemplateRegistry:
    """Versioned Human Provider templates; distinct from approval gates."""

    def __init__(self, *, package_id: str, package_version: str) -> None:
        self.package_id = package_id
        self.package_version = package_version
        self.templates: dict[str, type[Any]] = {}

    def provider_template(
        self, *, id: str, version: str | None = None
    ) -> Callable[[type[Any]], type[Any]]:
        def decorate(template: type[Any]) -> type[Any]:
            key = f"{id}@{version or self.package_version}"
            if key in self.templates:
                raise ValueError(f"duplicate human provider template: {key}")
            self.templates[key] = template
            return template

        return decorate


class StageTemplateRegistry:
    """Stage templates only produce editable draft instances, never graph writes."""

    def __init__(self, *, package_id: str, package_version: str) -> None:
        self.package_id = package_id
        self.package_version = package_version
        self.templates: dict[str, type[Any]] = {}

    def stage_template(
        self, *, id: str, version: str | None = None
    ) -> Callable[[type[Any]], type[Any]]:
        def decorate(template: type[Any]) -> type[Any]:
            required = {
                "input_schema",
                "output_schema",
                "acceptance",
                "checkpoint",
                "failure_boundary",
            }
            missing = [name for name in required if not hasattr(template, name)]
            if missing:
                raise TypeError("stage template is missing " + ", ".join(sorted(missing)))
            key = f"{id}@{version or self.package_version}"
            if key in self.templates:
                raise ValueError(f"duplicate stage template: {key}")
            self.templates[key] = template
            return template

        return decorate
