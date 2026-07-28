from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from typing import Any, cast

from agent_contracts.base import JsonObject
from jsonschema import Draft202012Validator
from model_gateway import ModelGateway, ModelGatewayError, ModelProfile

from builtin_capabilities.files import (
    bind_artifact,
    extract_document_text,
    inspect_artifact,
)
from builtin_capabilities.literature import (
    literature_catalog_query,
    literature_evidence_retrieve,
    literature_fulltext_resolve,
)
from builtin_capabilities.literature_acquisition import (
    literature_catalog_merge,
    literature_keyword_plan_build,
    literature_oa_download,
    literature_oa_resolve,
    literature_pdf_validate,
    literature_pubmed_fetch_metadata,
    literature_pubmed_search,
)
from builtin_capabilities.mronj.pipeline import _fallback_advice
from builtin_capabilities.mronj.resources import release_resource_files
from builtin_capabilities.mronj.rules import build_patient_profile, score_risk, validate_profile
from builtin_capabilities.paper import (
    paper_chunk_understand,
    paper_export,
    paper_extraction_build,
    paper_graph_build,
    paper_normalize,
    paper_knowledge_build,
    paper_relation_analyze,
    paper_section_analyze,
    paper_section_synthesize,
    paper_structure_parse,
    paper_synthesize,
)
from builtin_capabilities.runtime import (
    CapabilityExecutionContext,
    CapabilityExecutionResult,
    MemoryWorkspaceArtifactStore,
)

Executor = Callable[..., Awaitable[Any]]
LegacyExecutor = Callable[[JsonObject], Awaitable[JsonObject]]
ContextExecutor = Callable[
    [CapabilityExecutionContext, JsonObject],
    Awaitable[JsonObject | CapabilityExecutionResult],
]
class ExecutorRegistry:
    def __init__(self) -> None:
        self._executors: dict[str, Executor] = {}

    def register(self, name: str, executor: LegacyExecutor | ContextExecutor) -> None:
        if name in self._executors:
            raise KeyError(f"executor is already registered: {name}")
        signature = inspect.signature(executor)
        positional = [
            parameter
            for parameter in signature.parameters.values()
            if parameter.kind
            in {inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD}
        ]

        async def normalized(*args: Any) -> Any:
            if len(args) == 1:
                legacy_call = True
                state = args[0]
                context = CapabilityExecutionContext(
                    workspace_id="legacy",
                    run_id="legacy",
                    invocation_id="legacy",
                    artifact_workspace=MemoryWorkspaceArtifactStore("legacy", "legacy"),
                )
            elif len(args) == 2:
                legacy_call = False
                context, state = args
            else:
                raise TypeError(f"executor {name} expects state or capability context and state")
            if not isinstance(context, CapabilityExecutionContext) or not isinstance(state, dict):
                raise TypeError(f"executor {name} received invalid execution arguments")
            raw: Any
            callable_executor = cast(Any, executor)
            if len(positional) == 1:
                raw = await callable_executor(state)
            elif len(positional) == 2:
                raw = await callable_executor(context, state)
            else:
                raise TypeError(f"executor {name} must accept state or context and state")
            if isinstance(raw, CapabilityExecutionResult):
                result = raw
            elif isinstance(raw, dict):
                result = CapabilityExecutionResult(output=raw)
            else:
                raise TypeError(f"executor {name} must return an object")
            return result.output if legacy_call else result

        self._executors[name] = normalized

    def require(self, name: str) -> Executor:
        try:
            return self._executors[name]
        except KeyError as exc:
            raise KeyError(f"unknown executor: {name}") from exc


async def structured_generate(state: JsonObject) -> JsonObject:
    return _structured_fallback(state, reason="model_not_configured")


async def _structured_generate_with_gateway(
    state: JsonObject,
    *,
    gateway: ModelGateway,
    profile: ModelProfile,
) -> JsonObject:
    schema = state.get("schema")
    if not isinstance(schema, dict):
        raise ValueError("schema must be an object")
    raw_messages = state.get("messages")
    messages: list[dict[str, str]]
    if isinstance(raw_messages, list) and all(isinstance(item, dict) for item in raw_messages):
        messages = [
            {"role": str(item.get("role") or "user"), "content": str(item.get("content") or "")}
            for item in raw_messages
        ]
    else:
        messages = [{"role": "user", "content": str(state.get("prompt") or "")}]
    try:
        response = await gateway.structured_generate(
            profile=profile,
            messages=messages,
            output_schema=schema,
        )
    except ModelGatewayError:
        return _structured_fallback(state, reason="model_request_failed")
    return {
        **state,
        "structured_output": response.output,
        "model_profile": f"{profile.id}@{profile.version}",
        "model_usage": {
            "model": response.model,
            "prompt_tokens": response.usage.prompt_tokens,
            "completion_tokens": response.usage.completion_tokens,
            "total_tokens": response.usage.total_tokens,
            "latency_seconds": response.usage.latency_seconds,
        },
    }


def _structured_fallback(state: JsonObject, *, reason: str) -> JsonObject:
    candidate = state.get("fallback_output")
    schema = state.get("schema")
    if not isinstance(candidate, dict) or not isinstance(schema, dict):
        raise ModelGatewayError(
            "model gateway is unavailable and no structured fallback was supplied"
        )
    Draft202012Validator(schema).validate(candidate)
    return {
        **state,
        "structured_output": candidate,
        "warnings": [f"structured generation used fallback: {reason}"],
    }


async def evaluate_schema_validity(state: JsonObject) -> JsonObject:
    schema = state.get("schema")
    if not isinstance(schema, dict):
        raise ValueError("schema must be an object")
    errors = [
        error.message for error in Draft202012Validator(schema).iter_errors(state.get("candidate"))
    ]
    return {
        **state,
        "evaluation": {"passed": not errors, "errors": errors},
    }


async def evaluate_rule_assertions(state: JsonObject) -> JsonObject:
    candidate = state.get("candidate")
    assertions = state.get("assertions")
    if not isinstance(candidate, dict) or not isinstance(assertions, list):
        raise ValueError("candidate must be an object and assertions must be a list")
    failures: list[str] = []
    for index, assertion in enumerate(assertions):
        if not isinstance(assertion, dict):
            failures.append(f"assertion {index} is not an object")
            continue
        path = str(assertion.get("path") or "").removeprefix("$.")
        present, value = _read_path(candidate, path)
        operator = assertion.get("operator")
        if operator == "exists" and not present:
            failures.append(f"{path} does not exist")
        elif operator == "eq" and (not present or value != assertion.get("value")):
            failures.append(f"{path} does not equal the expected value")
    return {
        **state,
        "evaluation": {"passed": not failures, "errors": failures},
    }


def _read_path(candidate: JsonObject, path: str) -> tuple[bool, object]:
    current: object = candidate
    for part in path.split("."):
        if not part:
            continue
        if not isinstance(current, dict) or part not in current:
            return False, None
        current = current[part]
    return True, current


def create_executor_registry(
    *,
    model_gateway: ModelGateway | None = None,
    model_profile: ModelProfile | None = None,
) -> ExecutorRegistry:
    if (model_gateway is None) != (model_profile is None):
        raise ValueError("model_gateway and model_profile must be supplied together")
    registry = ExecutorRegistry()
    registry.register("artifact.bind", bind_artifact)
    registry.register("artifact.inspect", inspect_artifact)
    registry.register("document.extract", extract_document_text)
    registry.register("literature.catalog-query", literature_catalog_query)
    registry.register("literature.fulltext-resolve", literature_fulltext_resolve)
    registry.register("literature.evidence-retrieve", literature_evidence_retrieve)
    registry.register("literature.keyword-plan-build", literature_keyword_plan_build)
    registry.register("literature.pubmed-search", literature_pubmed_search)
    registry.register("literature.pubmed-fetch-metadata", literature_pubmed_fetch_metadata)
    registry.register("literature.catalog-merge", literature_catalog_merge)
    registry.register("literature.oa-resolve", literature_oa_resolve)
    registry.register("literature.oa-download", literature_oa_download)
    registry.register("literature.pdf-validate", literature_pdf_validate)
    registry.register("file.inspect", inspect_file)
    registry.register("document.text-extract", extract_document_text)
    registry.register("mronj.profile-extract", extract_profile_v1_0_0)
    registry.register("mronj.profile-extract.v1.0.1", extract_profile)
    registry.register("structured-data.validate", validate_structured_data)
    registry.register("mronj.risk-score", score_mronj)
    if model_gateway is not None and model_profile is not None:
        async def configured_structured_generate(state: JsonObject) -> JsonObject:
            return await _structured_generate_with_gateway(
                state,
                gateway=model_gateway,
                profile=model_profile,
            )

        registry.register("llm.structured-generate", configured_structured_generate)
    else:
        registry.register("llm.structured-generate", structured_generate)
    registry.register("evaluation.schema-validity", evaluate_schema_validity)
    registry.register("evaluation.rule-assertion", evaluate_rule_assertions)
    registry.register("paper.normalize", paper_normalize)
    registry.register("paper.structure-parse", paper_structure_parse)
    registry.register("paper.extraction-build", paper_extraction_build)
    registry.register("paper.graph-build", paper_graph_build)
    registry.register("paper.export", paper_export)
    if model_gateway is not None and model_profile is not None:

        async def configured_chunk_understand(
            context: CapabilityExecutionContext,
            state: JsonObject,
        ) -> CapabilityExecutionResult:
            return await paper_chunk_understand(
                context,
                state,
                gateway=model_gateway,
                profile=model_profile,
            )

        async def configured_section_analyze(
            context: CapabilityExecutionContext,
            state: JsonObject,
        ) -> CapabilityExecutionResult:
            return await paper_section_analyze(
                context,
                state,
                gateway=model_gateway,
                profile=model_profile,
            )

        async def configured_relation_analyze(
            context: CapabilityExecutionContext,
            state: JsonObject,
        ) -> CapabilityExecutionResult:
            return await paper_relation_analyze(
                context,
                state,
                gateway=model_gateway,
                profile=model_profile,
            )

        async def configured_section_synthesize(
            context: CapabilityExecutionContext,
            state: JsonObject,
        ) -> CapabilityExecutionResult:
            return await paper_section_synthesize(
                context,
                state,
                gateway=model_gateway,
                profile=model_profile,
            )

        async def configured_knowledge_build(
            context: CapabilityExecutionContext,
            state: JsonObject,
        ) -> CapabilityExecutionResult:
            return await paper_knowledge_build(
                context,
                state,
                gateway=model_gateway,
                profile=model_profile,
            )

        async def configured_synthesize(
            context: CapabilityExecutionContext,
            state: JsonObject,
        ) -> CapabilityExecutionResult:
            return await paper_synthesize(
                context,
                state,
                gateway=model_gateway,
                profile=model_profile,
            )

        registry.register("paper.chunk-understand", configured_chunk_understand)
        registry.register("paper.section-analyze", configured_section_analyze)
        registry.register("paper.section-synthesize", configured_section_synthesize)
        registry.register("paper.relation-analyze", configured_relation_analyze)
        registry.register("paper.knowledge-build", configured_knowledge_build)
        registry.register("paper.synthesize", configured_synthesize)
    else:
        registry.register("paper.chunk-understand", paper_chunk_understand)
        registry.register("paper.section-analyze", paper_section_analyze)
        registry.register("paper.section-synthesize", paper_section_synthesize)
        registry.register("paper.relation-analyze", paper_relation_analyze)
        registry.register("paper.knowledge-build", paper_knowledge_build)
        registry.register("paper.synthesize", paper_synthesize)
    return registry
