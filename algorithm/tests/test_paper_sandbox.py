from __future__ import annotations

import base64
import io
from types import SimpleNamespace

import jsonpatch
import pytest
from agent_contracts import (
    CustomerCustomizationRequest,
    PaperAnalysisConfig,
    StructuredPaperAnalysis,
    content_sha256,
)
from agent_contracts.solutions import UpdateNodeConfigCommand
from algorithm_core import (
    AlgorithmExecutionContext,
    CapabilityCatalog,
    CustomerCustomizationEngine,
    DeliveryClosureResolver,
    GraphCommandCompiler,
    build_section_paper_manifest,
    build_standard_paper_manifest,
)
from algorithm_core.handlers import RunSolutionHandler
from algorithm_core.validation import AlgorithmManifestValidator
from algorithm_task_worker.worker import _persisted_output, _step_state_summary
from builtin_capabilities.catalog import builtin_manifests
from builtin_capabilities.files import bind_artifact, extract_document_text
from builtin_capabilities.paper import (
    paper_chunk_understand,
    paper_extraction_build,
    paper_normalize,
)
from builtin_capabilities.runtime import (
    CapabilityExecutionContext,
    MemoryWorkspaceArtifactStore,
)
from docx import Document
from pypdf import PdfWriter

PAPER_TEXT = """Evidence-Grounded Analysis of Adaptive Agent Workflows
Ada Example, Bo Researcher
2026

Abstract

This study evaluates an adaptive workflow model with traceable evidence. The results show that
bounded planning improves reproducibility while retaining controlled flexibility.

1 Introduction

Agent systems need explicit capability boundaries. We introduce a fixed delivery allowlist and
measure how replanning changes execution quality.

2 Methods

The experiment uses a deterministic dataset of 120 workflow cases. The method compares a static
pipeline with a bounded adaptive planner and records every source-to-claim relation.

3 Results

The bounded planner achieved higher evidence coverage and produced no calls outside its locked
capability set. The result suggests that explicit stop conditions reduce runaway execution.

4 Limitations

The sample is synthetic and the model evaluation covers only one domain.

5 Conclusion

Traceable evidence and bounded planning can coexist in a practical agent platform.
"""


def _source(text: str = PAPER_TEXT) -> dict[str, object]:
    return {
        "artifact_id": "artifact-paper-001",
        "filename": "adaptive-agent-paper.md",
        "content_type": "text/markdown",
        "content_base64": base64.b64encode(text.encode("utf-8")).decode("ascii"),
    }


async def _normalize_source(
    context: CapabilityExecutionContext,
    source: dict[str, object],
):
    state = await bind_artifact({"paper_source": source})
    state = await extract_document_text(state)
    return await paper_normalize(context, state)


@pytest.mark.parametrize(
    "builder",
    [build_standard_paper_manifest, build_section_paper_manifest],
)
def test_paper_manifests_validate_with_shared_file_capabilities(builder: object) -> None:
    catalog = CapabilityCatalog(builtin_manifests())
    manifest = builder(catalog)  # type: ignore[operator]
    AlgorithmManifestValidator(catalog).validate(manifest)
    shared_nodes = [
        node
        for node in manifest.nodes
        if node.capability.id in {"artifact.bind", "artifact.inspect", "document.extract"}
    ]
    assert shared_nodes
    assert all(node.config == {} for node in shared_nodes)


def test_standard_paper_manifest_can_disable_parallel_analysis() -> None:
    catalog = CapabilityCatalog(builtin_manifests())
    manifest = build_standard_paper_manifest(catalog, parallel_analysis=False)

    assert len(manifest.edges) == len(manifest.nodes) - 1
    assert [(edge.source, edge.target) for edge in manifest.edges] == [
        (source.id, target.id)
        for source, target in zip(manifest.nodes, manifest.nodes[1:], strict=True)
    ]


@pytest.mark.asyncio
async def test_section_only_paper_manifest_runs_without_knowledge_pipeline() -> None:
    catalog = CapabilityCatalog(builtin_manifests())
    manifest = build_section_paper_manifest(catalog)
    result = await RunSolutionHandler(catalog=catalog).execute(
        AlgorithmExecutionContext(
            algorithm_task_id="run-section-only",
            trace_id="trace-section-only",
            workspace_id="workspace-a",
            artifact_workspace=MemoryWorkspaceArtifactStore(
                "workspace-a",
                "run-section-only",
            ),
        ),
        {
            "kind": "RUN_SOLUTION",
            "manifest": manifest.model_dump(mode="json"),
            "entrypoint": "main",
            "input": {"paper_source": _source()},
        },
    )

    analysis = StructuredPaperAnalysis.model_validate(result.output)
    assert analysis.section_analyses
    assert analysis.knowledge == []
    assert analysis.evidence_links == []
    assert analysis.lineage.nodes == []
    assert analysis.quality.passed


@pytest.mark.asyncio
async def test_standard_paper_manifest_runs_in_sandbox_with_traceable_output() -> None:
    catalog = CapabilityCatalog(builtin_manifests())
    manifest = build_standard_paper_manifest(
        catalog,
        config=PaperAnalysisConfig(confidence_threshold=0.8),
    )
    store = MemoryWorkspaceArtifactStore("workspace-a", "run-a")
    result = await RunSolutionHandler(catalog=catalog).execute(
        AlgorithmExecutionContext(
            algorithm_task_id="run-a",
            trace_id="trace-a",
            workspace_id="workspace-a",
            artifact_workspace=store,
        ),
        {
            "kind": "RUN_SOLUTION",
            "manifest": manifest.model_dump(mode="json"),
            "entrypoint": "main",
            "input": {"paper_source": _source()},
        },
    )
    analysis = StructuredPaperAnalysis.model_validate(result.output)
    assert [node.capability.id for node in manifest.nodes] == [
        "artifact.bind",
        "artifact.inspect",
        "document.extract",
        "paper.normalize",
        "paper.structure-parse",
        "paper.chunk-understand",
        "paper.section-analyze",
        "paper.relation-analyze",
        "paper.extraction-build",
        "paper.knowledge-build",
        "paper.graph-build",
        "paper.synthesize",
        "paper.export",
    ]
    assert [block.id for block in manifest.business_blocks] == [
        "document_preparation",
        "paper_normalization",
        "semantic_analysis",
        "knowledge_evidence",
        "result_delivery",
    ]
    node_by_capability = {node.capability.id: node.id for node in manifest.nodes}
    edges = {(edge.source, edge.target) for edge in manifest.edges}
    assert (
        node_by_capability["paper.structure-parse"],
        node_by_capability["paper.chunk-understand"],
    ) in edges
    assert (
        node_by_capability["paper.structure-parse"],
        node_by_capability["paper.relation-analyze"],
    ) in edges
    assert (
        node_by_capability["paper.chunk-understand"],
        node_by_capability["paper.section-analyze"],
    ) in edges
    assert (
        node_by_capability["paper.chunk-understand"],
        node_by_capability["paper.extraction-build"],
    ) in edges
    assert analysis.knowledge
    assert analysis.evidence_links
    assert all(1 <= len(item.evidence_link_ids) <= 3 for item in analysis.knowledge)
    assert analysis.quality.review_required_count > 0
    assert analysis.lineage.nodes and analysis.lineage.edges
    assert analysis.deterministic_digest == content_sha256(
        {
            key: value
            for key, value in analysis.model_dump(mode="json").items()
            if key != "deterministic_digest"
        }
    )
    assert result.artifacts
    assert all(
        item.internal_object_key.startswith("workspaces/workspace-a/runs/run-a/paper/")
        for item in result.artifacts
    )
    assert any(
        item.filename == "paper-lineage.svg" and item.content_type == "image/svg+xml"
        for item in result.artifacts
    )
    assert any("fallback" in warning for warning in analysis.warnings)
    assert any("MinerU is unavailable" in warning for warning in analysis.warnings)
    persisted = _persisted_output(result.output, result.artifacts)
    assert persisted["counts"]["knowledge"] == len(analysis.knowledge)
    assert "knowledge" not in persisted
    assert persisted["analysis_artifact"]["filename"] == "paper-analysis.json"
    step_summary = _step_state_summary(
        {
            "paper_source": {"text": PAPER_TEXT},
            "paper_chunks": analysis.model_dump(mode="json")["chunks"],
        }
    )
    assert PAPER_TEXT not in str(step_summary)


@pytest.mark.asyncio
async def test_paper_sandbox_is_deterministic_without_model() -> None:
    catalog = CapabilityCatalog(builtin_manifests())
    manifest = build_standard_paper_manifest(catalog)
    digests: list[str] = []
    for run_id in ("first", "second"):
        result = await RunSolutionHandler(catalog=catalog).execute(
            AlgorithmExecutionContext(
                algorithm_task_id=run_id,
                trace_id=run_id,
                workspace_id="workspace-a",
                artifact_workspace=MemoryWorkspaceArtifactStore("workspace-a", run_id),
            ),
            {
                "kind": "RUN_SOLUTION",
                "manifest": manifest.model_dump(mode="json"),
                "entrypoint": "main",
                "input": {"paper_source": _source()},
            },
        )
        digests.append(StructuredPaperAnalysis.model_validate(result.output).deterministic_digest)
    assert digests[0] == digests[1]


@pytest.mark.asyncio
async def test_shared_extractor_rejects_invalid_paper_files_and_unsafe_artifact_paths() -> None:
    store = MemoryWorkspaceArtifactStore("workspace-a", "run-a")
    context = CapabilityExecutionContext(
        workspace_id="workspace-a",
        run_id="run-a",
        invocation_id="invoke-a",
        artifact_workspace=store,
    )
    with pytest.raises(ValueError, match="invalid PDF signature"):
        await extract_document_text(
            {
                "paper_source": {
                    "filename": "broken.pdf",
                    "content_base64": base64.b64encode(b"not a PDF").decode("ascii"),
                }
            }
        )
    with pytest.raises(ValueError, match="invalid DOCX container"):
        await extract_document_text(
            {
                "paper_source": {
                    "filename": "broken.docx",
                    "content_base64": base64.b64encode(b"not a DOCX").decode("ascii"),
                }
            }
        )
    with pytest.raises(ValueError, match="relative paths"):
        await store.write_json("../escape.json", {})
    with pytest.raises(ValueError, match="relative paths"):
        await store.write_json("/absolute.json", {})


@pytest.mark.asyncio
async def test_normalization_supports_docx_scanned_pdf_and_typed_source_units() -> None:
    context = CapabilityExecutionContext(
        workspace_id="workspace-a",
        run_id="normalize-formats",
        invocation_id="normalize",
        artifact_workspace=MemoryWorkspaceArtifactStore("workspace-a", "normalize-formats"),
    )
    document = Document()
    document.add_heading("Traceable Research", level=1)
    document.add_paragraph("Abstract")
    document.add_paragraph("The study reports evidence-grounded results.")
    docx_buffer = io.BytesIO()
    document.save(docx_buffer)
    docx_result = await _normalize_source(
        context,
        {
            "filename": "paper.docx",
            "content_base64": base64.b64encode(docx_buffer.getvalue()).decode("ascii"),
        },
    )
    assert docx_result.output["paper_identity"]["title"] == "Traceable Research"

    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    pdf_buffer = io.BytesIO()
    writer.write(pdf_buffer)
    scanned_result = await _normalize_source(
        context,
        {
            "filename": "scanned.pdf",
            "content_base64": base64.b64encode(pdf_buffer.getvalue()).decode("ascii"),
        },
    )
    assert any("scanned-pdf fallback" in warning for warning in scanned_result.warnings)
    assert scanned_result.output["raw_content_units"]

    typed_result = await _normalize_source(
        context,
        {
            "filename": "typed.md",
            "text": (
                "Typed Units\n\n"
                "Figure 1 Workflow overview\n\n"
                "$$y = f(x)$$\n\n"
                "| Metric | Value |\n\n"
                "[1] Example et al. Traceable systems."
            ),
        },
    )
    units = typed_result.output["raw_content_units"]
    kinds = {item["kind"] for item in units}
    assert {"figure", "formula", "table", "reference"}.issubset(kinds)
    assert all(
        item["source"]["start_offset"] is not None
        and item["source"]["end_offset"] > item["source"]["start_offset"]
        for item in units
    )


def test_delivery_lock_contains_node_bound_model_and_policy_resources() -> None:
    catalog = CapabilityCatalog(builtin_manifests())
    manifest = build_standard_paper_manifest(catalog)
    lock, delivery = DeliveryClosureResolver(catalog).resolve(manifest)
    bound = {
        (resource.id, resource.version, resource.content_sha256)
        for node in manifest.nodes
        for resource in node.resource_bindings.values()
    }
    assert bound.issubset(
        {(resource.id, resource.version, resource.content_sha256) for resource in lock.resources}
    )
    assert lock.resources == delivery.resources


def test_customer_rule_and_low_confidence_review_produce_unified_proposal() -> None:
    catalog = CapabilityCatalog(builtin_manifests())
    manifest = build_standard_paper_manifest(catalog)
    request = CustomerCustomizationRequest(
        base_revision=1,
        instruction=(
            "针对特定论文类型使用客户专属提取规则，并在提取置信度低于 80% 时进入人工复核。"
        ),
        acceptance_criteria=[
            "低置信度抽取必须进入人工复核",
            "每条知识最多关联三条证据",
        ],
        selected_block_ids=["semantic_analysis", "knowledge_evidence"],
        classifications={"paper_type": "clinical-research"},
        business_terms={"人工复核": "human_review"},
    )
    decision, proposal = CustomerCustomizationEngine(catalog).analyze(
        request_id="customization-001",
        workspace_id="workspace-a",
        request=request,
        manifest=manifest,
    )
    assert decision.mode.value == "RESOURCE_VERSION"
    assert "RESOURCE_VERSION + COMPOSE" in decision.rationale
    assert proposal.validation.valid
    assert proposal.resource_drafts[0].content["low_confidence_action"] == "human_review"
    assert any(command.command == "bind_node_resource" for command in proposal.commands)
    assert any(command.command == "update_node_config" for command in proposal.commands)
    extraction = next(
        node for node in proposal.manifest.nodes if node.capability.id == "paper.extraction-build"
    )
    assert extraction.config["confidence_threshold"] == 0.8


def test_cross_block_customization_requires_second_confirmation() -> None:
    catalog = CapabilityCatalog(builtin_manifests())
    manifest = build_standard_paper_manifest(catalog)
    request = CustomerCustomizationRequest(
        base_revision=1,
        instruction="使用客户专属规则，置信度低于 70% 时人工复核",
        selected_block_ids=["semantic_analysis"],
    )
    _, proposal = CustomerCustomizationEngine(catalog).analyze(
        request_id="customization-002",
        workspace_id="workspace-a",
        request=request,
        manifest=manifest,
    )
    assert not proposal.validation.valid
    assert proposal.scope_expansion is not None
    assert proposal.scope_expansion.required
    assert "knowledge_evidence" in proposal.scope_expansion.to_block_ids


def test_customer_threshold_can_be_declared_in_acceptance_criteria() -> None:
    catalog = CapabilityCatalog(builtin_manifests())
    manifest = build_standard_paper_manifest(catalog)
    request = CustomerCustomizationRequest(
        base_revision=1,
        instruction="使用客户专属提取规则，并将低置信度内容转人工复核",
        acceptance_criteria=["置信度低于 0.9 时标记人工复核"],
        selected_block_ids=["knowledge_evidence"],
    )
    decision, proposal = CustomerCustomizationEngine(catalog).analyze(
        request_id="customization-acceptance-threshold",
        workspace_id="workspace-a",
        request=request,
        manifest=manifest,
    )

    assert decision.resource_drafts[0].content["confidence_threshold"] == 0.9
    assert decision.resource_drafts[0].proposed_version.startswith("1.0.0+")
    assert any(command.command == "update_node_config" for command in proposal.commands)
    knowledge = next(
        node for node in proposal.manifest.nodes if node.capability.id == "paper.knowledge-build"
    )
    assert knowledge.config["confidence_threshold"] == 0.9


def test_customer_proposal_migrates_legacy_paper_revision_before_customizing() -> None:
    catalog = CapabilityCatalog(builtin_manifests())
    current = build_standard_paper_manifest(catalog)
    legacy_data = current.model_dump(mode="json")
    for node in legacy_data["nodes"]:
        node["capability"]["content_sha256"] = "0" * 64
        config = node["config"]
        config["goal"] = config.pop("analysis_goal")
        config["language"] = config.pop("output_language")
        config["depth"] = config.pop("analysis_depth")
    legacy = type(current).model_validate(legacy_data)
    request = CustomerCustomizationRequest(
        base_revision=2,
        instruction="使用客户专属提取规则，并将低置信度内容转人工复核",
        acceptance_criteria=["置信度低于 0.9 时标记人工复核"],
        selected_block_ids=["knowledge_evidence"],
    )

    _, proposal = CustomerCustomizationEngine(catalog).analyze(
        request_id="customization-legacy-upgrade",
        workspace_id="workspace-a",
        request=request,
        manifest=legacy,
    )

    applied = jsonpatch.apply_patch(
        legacy.model_dump(mode="json"),
        proposal.patch,
        in_place=False,
    )
    assert applied == proposal.manifest.model_dump(mode="json")
    assert proposal.validation.valid
    for node in proposal.manifest.nodes:
        assert node.capability.content_sha256 == catalog.require(
            node.capability.id,
            node.capability.version,
        ).content_sha256
        assert "goal" not in node.config
        assert "language" not in node.config
        assert "depth" not in node.config
    knowledge = next(
        node
        for node in proposal.manifest.nodes
        if node.capability.id == "paper.knowledge-build"
    )
    assert knowledge.config["confidence_threshold"] == 0.9


def test_customer_language_depth_threshold_and_evidence_limit_are_configuration() -> None:
    catalog = CapabilityCatalog(builtin_manifests())
    manifest = build_standard_paper_manifest(catalog)
    request = CustomerCustomizationRequest(
        base_revision=1,
        instruction="输出中文，进行深度分析，置信度阈值为 70%，每条知识最多 2 条证据",
    )
    decision, proposal = CustomerCustomizationEngine(catalog).analyze(
        request_id="customization-configure",
        workspace_id="workspace-a",
        request=request,
        manifest=manifest,
    )

    assert decision.mode.value == "CONFIGURE"
    assert proposal.validation.valid
    knowledge = next(
        node for node in proposal.manifest.nodes if node.capability.id == "paper.knowledge-build"
    )
    assert knowledge.config["output_language"] == "zh-CN"
    assert knowledge.config["analysis_depth"] == "deep"
    assert knowledge.config["confidence_threshold"] == 0.7
    assert knowledge.config["max_evidence_links"] == 2


def test_add_human_review_is_a_composition_proposal() -> None:
    catalog = CapabilityCatalog(builtin_manifests())
    manifest = build_standard_paper_manifest(catalog)
    request = CustomerCustomizationRequest(
        base_revision=1,
        instruction="在知识生成后增加人工复核",
        selected_block_ids=["knowledge_evidence"],
    )
    decision, proposal = CustomerCustomizationEngine(catalog).analyze(
        request_id="customization-compose-review",
        workspace_id="workspace-a",
        request=request,
        manifest=manifest,
    )

    assert decision.mode.value == "COMPOSE"
    assert proposal.validation.valid
    assert [command.command for command in proposal.commands] == ["set_node_approval"]
    knowledge = next(
        node for node in proposal.manifest.nodes if node.capability.id == "paper.knowledge-build"
    )
    assert knowledge.approval.required
    assert knowledge.approval.role == "Reviewer"


def test_new_ocr_requirement_returns_capability_gap_without_fake_node() -> None:
    catalog = CapabilityCatalog(builtin_manifests())
    manifest = build_standard_paper_manifest(catalog)
    request = CustomerCustomizationRequest(
        base_revision=1,
        instruction="为扫描论文接入新的 OCR 方法和客户外部接口",
        selected_block_ids=["document_preparation"],
    )
    decision, proposal = CustomerCustomizationEngine(catalog).analyze(
        request_id="customization-gap",
        workspace_id="workspace-a",
        request=request,
        manifest=manifest,
    )

    assert decision.mode.value == "CAPABILITY_GAP"
    assert decision.capability_gap is not None
    assert not proposal.validation.valid
    assert proposal.commands == []
    assert proposal.manifest == manifest


def test_customer_cannot_modify_a_non_open_configuration_field() -> None:
    catalog = CapabilityCatalog(builtin_manifests())
    manifest = build_standard_paper_manifest(catalog)
    target = manifest.nodes[0]
    with pytest.raises(ValueError, match="not customer-overridable"):
        GraphCommandCompiler(catalog).apply(
            manifest,
            [
                UpdateNodeConfigCommand(
                    node_id=target.id,
                    config={**target.config, "internal_executor": "forbidden"},
                )
            ],
        )


@pytest.mark.asyncio
async def test_approved_workspace_rule_is_consumed_by_sandbox() -> None:
    catalog = CapabilityCatalog(builtin_manifests())
    manifest = build_standard_paper_manifest(catalog)
    request = CustomerCustomizationRequest(
        base_revision=1,
        instruction=(
            "针对特定论文类型使用客户专属提取规则，置信度低于 80% 时进入人工复核"
        ),
        selected_block_ids=["semantic_analysis", "knowledge_evidence"],
        classifications={"paper_type": "clinical-research"},
        business_terms={"人工复核": "human_review"},
    )
    _, proposal = CustomerCustomizationEngine(catalog).analyze(
        request_id="customization-sandbox",
        workspace_id="workspace-a",
        request=request,
        manifest=manifest,
    )
    draft = proposal.resource_drafts[0]
    result = await RunSolutionHandler(catalog=catalog).execute(
        AlgorithmExecutionContext(
            algorithm_task_id="customized-run",
            trace_id="customized-run",
            workspace_id="workspace-a",
            artifact_workspace=MemoryWorkspaceArtifactStore(
                "workspace-a",
                "customized-run",
            ),
        ),
        {
            "kind": "RUN_SOLUTION",
            "manifest": proposal.manifest.model_dump(mode="json"),
            "entrypoint": "main",
            "input": {"paper_source": _source()},
            "resolved_resources": {
                f"{draft.resource_id}@{draft.proposed_version}": draft.content,
            },
        },
    )
    analysis = StructuredPaperAnalysis.model_validate(result.output)
    reviewed = [
        statement
        for statement in analysis.knowledge
        if statement.qualifiers["review_required"]
    ]
    assert reviewed
    assert all(
        item.qualifiers["review_action"] == "human_review" for item in reviewed
    )
    assert all(
        item.qualifiers["classifications"]["paper_type"] == "clinical-research"
        for item in reviewed
    )
    assert analysis.quality.review_required_count == len(reviewed)
    low_confidence_issue = next(
        issue
        for issue in analysis.quality.issues
        if issue.code == "LOW_CONFIDENCE_EXTRACTION"
    )
    assert len(low_confidence_issue.related_ids) == len(reviewed)


@pytest.mark.asyncio
async def test_node_scoped_threshold_overrides_ingest_snapshot() -> None:
    store = MemoryWorkspaceArtifactStore("workspace-a", "threshold-run")
    context = CapabilityExecutionContext(
        workspace_id="workspace-a",
        run_id="threshold-run",
        invocation_id="extract",
        artifact_workspace=store,
    )
    result = await paper_extraction_build(
        context,
        {
            "paper_config": {"confidence_threshold": 0.65},
            "config": {"confidence_threshold": 0.9},
            "paper_chunks": [
                {
                    "id": "chunk-1",
                    "document_id": "document-1",
                    "section_id": "section-1",
                    "ordinal": 0,
                    "text": "A sufficiently long source chunk used for threshold verification.",
                    "source_unit_ids": ["unit-1"],
                    "source_references": [
                        {
                            "id": "source-1",
                            "document_id": "document-1",
                            "content_unit_id": "unit-1",
                            "chunk_id": "chunk-1",
                            "quote": "threshold verification",
                        }
                    ],
                    "token_count": 9,
                }
            ],
            "chunk_understandings": [
                {
                    "chunk_id": "chunk-1",
                    "summary": "A supported statement.",
                    "claims": ["A supported statement."],
                    "confidence": 0.72,
                    "generator": {"generator": "deterministic"},
                }
            ],
        },
    )

    assert result.output["extraction_units"][0]["review_required"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "model_output",
    [
        {
            "summary": "ungrounded low-confidence output",
            "concepts": [],
            "claims": [],
            "methods": [],
            "entities": [],
            "confidence": 0.2,
        },
        {"summary": 123, "confidence": "invalid"},
    ],
)
async def test_invalid_or_low_confidence_model_output_uses_fixed_fallback(
    model_output: dict[str, object],
) -> None:
    class FakeGateway:
        async def structured_generate(self, **_: object) -> object:
            return SimpleNamespace(
                output=model_output,
                model="fixed-paper-model",
                usage=SimpleNamespace(
                    prompt_tokens=10,
                    completion_tokens=5,
                ),
            )

    store = MemoryWorkspaceArtifactStore("workspace-a", "model-fallback")
    context = CapabilityExecutionContext(
        workspace_id="workspace-a",
        run_id="model-fallback",
        invocation_id="chunk",
        artifact_workspace=store,
    )
    chunk = {
        "id": "chunk-1",
        "document_id": "document-1",
        "section_id": "section-1",
        "ordinal": 0,
        "text": (
            "The experiment uses a deterministic dataset. "
            "The results show improved evidence coverage."
        ),
        "source_unit_ids": ["unit-1"],
        "source_references": [
            {
                "id": "source-1",
                "document_id": "document-1",
                "content_unit_id": "unit-1",
                "chunk_id": "chunk-1",
                "quote": "The results show improved evidence coverage.",
            }
        ],
        "token_count": 12,
    }
    result = await paper_chunk_understand(
        context,
        {
            "paper_config": {
                "confidence_threshold": 0.8,
            },
            "paper_chunks": [chunk],
        },
        gateway=FakeGateway(),  # type: ignore[arg-type]
        profile=SimpleNamespace(),  # type: ignore[arg-type]
    )
    understanding = result.output["chunk_understandings"][0]
    assert understanding["generator"]["generator"] == "model_fallback"
    assert understanding["summary"] != "ungrounded low-confidence output"
    assert result.warnings
