from __future__ import annotations

import pytest
from agent_contracts import ProviderExecutionRequest, ProviderExecutionResult, ProviderKind
from builtin_capabilities.bundle import load_bundle
from builtin_capabilities.sdk import (
    CapabilityRegistry,
    HumanTemplateRegistry,
    ProviderExecutorRegistry,
    StageTemplateRegistry,
    load_capability_bundles,
    load_provider_executors,
)
from capability_worker.providers import builtin_executor_ref
from pydantic import BaseModel


class Input(BaseModel):
    value: str


class Output(BaseModel):
    result: str


async def echo_capability(context: object, input: Input) -> Output:
    return Output(result=input.value)


def test_decorator_derives_schema_and_rejects_duplicate() -> None:
    registry = CapabilityRegistry(package_id="test.bundle", package_version="1.0.0")
    registry.function(id="test.echo", executor_ref="python.async@1.0.0")(echo_capability)
    assert registry.bundle().capabilities[0].input_schema["properties"]["value"]["type"] == "string"
    with pytest.raises(ValueError, match="duplicate"):
        registry.function(id="test.echo", executor_ref="python.async@1.0.0")(echo_capability)


class FunctionExecutor:
    kind = ProviderKind.FUNCTION

    def __init__(self, ref):
        self.ref = ref

    async def execute(self, request: ProviderExecutionRequest) -> ProviderExecutionResult:
        return ProviderExecutionResult(status="SUCCEEDED", output=request.input)


def test_executor_lookup_is_exact_ref_and_kind_checked() -> None:
    registry = CapabilityRegistry(package_id="test.bundle", package_version="1.0.0")
    registry.function(id="test.echo", executor_ref="python.async@1.0.0")(echo_capability)
    provider = registry.bundle().capabilities[0].provider
    executors = ProviderExecutorRegistry([provider.executor_ref])
    executors.register(FunctionExecutor(provider.executor_ref))
    assert executors.require(provider).ref == provider.executor_ref
    with pytest.raises(PermissionError, match="not deployed"):
        ProviderExecutorRegistry([]).register(FunctionExecutor(provider.executor_ref))


def test_builtin_bundle_has_one_binding_for_every_published_capability() -> None:
    bundle = load_bundle()
    assert {capability.id for capability in bundle.capabilities} == set(bundle.bindings)


def test_builtin_bundle_is_discovered_through_its_entry_point() -> None:
    bundles = load_capability_bundles()
    assert [(bundle.package_id, bundle.package_version) for bundle in bundles] == [
        ("builtin.capabilities", "2.0.0")
    ]


def test_deployment_executors_are_discovered_only_when_whitelisted() -> None:
    refs = [
        builtin_executor_ref(identifier)
        for identifier in ("python.async", "http.governed", "model.gateway", "agent.constrained")
    ]
    assert len(load_provider_executors(refs).registered()) == 4


def test_human_and_stage_templates_are_versioned_declarations() -> None:
    humans = HumanTemplateRegistry(package_id="test.templates", package_version="1.0.0")
    stages = StageTemplateRegistry(package_id="test.templates", package_version="1.0.0")

    @humans.provider_template(id="commercial-review")
    class CommercialReview:
        pass

    @stages.stage_template(id="literature-research")
    class LiteratureResearch:
        input_schema = {"type": "object"}
        output_schema = {"type": "object"}
        acceptance = {"kind": "schema"}
        checkpoint = "after-research"
        failure_boundary = "stage"

    assert humans.templates["commercial-review@1.0.0"] is CommercialReview
    assert stages.templates["literature-research@1.0.0"] is LiteratureResearch
    with pytest.raises(TypeError, match="missing"):

        @stages.stage_template(id="invalid")
        class InvalidStage:
            pass
