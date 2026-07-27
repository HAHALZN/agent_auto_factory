from __future__ import annotations

import re
from itertools import pairwise

from agent_contracts import (
    BusinessBlockSpec,
    CapabilityKind,
    PaperAnalysisConfig,
    SolutionManifest,
    content_sha256,
)
from agent_contracts.common import ApprovalPolicy
from agent_contracts.solutions import (
    ManifestEdge,
    ManifestEntrypoint,
    ManifestNode,
    VersionedResourceRef,
)
from builtin_capabilities.paper_resources import (
    PAPER_BLOCK_CLASSIFIER,
    PAPER_RELATION_CLASSIFIER,
    PAPER_SECTION_ANALYSIS,
    PAPER_SYNTHESIS,
    paper_model_resource_refs,
)

from algorithm_core.catalog import CapabilityCatalog

PAPER_CAPABILITY_CHAIN = (
    "artifact.bind",
    "artifact.inspect",
    "document.extract",
    "paper.ingest",
    "paper.structure-parse",
    "paper.chunk-understand",
    "paper.section-analyze",
    "paper.relation-analyze",
    "paper.extraction-build",
    "paper.knowledge-build",
    "paper.graph-build",
    "paper.synthesize",
    "paper.export",
)

PAPER_SECTION_CAPABILITY_CHAIN = (
    "artifact.bind",
    "artifact.inspect",
    "document.extract",
    "paper.ingest",
    "paper.structure-parse",
    "paper.chunk-understand",
    "paper.section-analyze",
    "paper.section-synthesize",
    "paper.export",
)

LITERATURE_PAPER_CAPABILITY_CHAIN = (
    "literature.catalog-query",
    "literature.fulltext-resolve",
    *PAPER_CAPABILITY_CHAIN,
)


def _paper_node_id(index: int, capability_id: str) -> str:
    """Keep established paper node identifiers stable as shared atoms are introduced."""
    shared_prefix = {
        "artifact.bind": "artifact_bind",
        "artifact.inspect": "artifact_inspect",
        "document.extract": "document_extract",
    }
    if capability_id in shared_prefix:
        return shared_prefix[capability_id]
    paper_index = index - 3
    return f"paper_{paper_index:02d}_{capability_id.rsplit('.', 1)[-1].replace('-', '_')}"


def _nodes_for_capabilities(
    nodes: list[ManifestNode],
    capability_ids: set[str],
) -> list[str]:
    return [node.id for node in nodes if node.capability.id in capability_ids]


def paper_scope_excludes_knowledge(text: str) -> bool:
    normalized = re.sub(r"\s+", "", text.lower())
    return any(
        marker in normalized
        for marker in (
            "不包含知识解析",
            "不包含知识提取",
            "不需要知识解析",
            "不需要知识提取",
            "不要知识解析",
            "不要知识提取",
            "不做知识解析",
            "不做知识提取",
            "不生成知识",
            "移除知识解析",
            "删除知识解析",
            "去掉知识解析",
            "只保留结构和章节",
            "仅保留结构和章节",
            "只需要结构和章节",
            "仅需要结构和章节",
        )
    )


def build_standard_paper_manifest(
    catalog: CapabilityCatalog,
    *,
    solution_version: str = "1.0.0",
    config: PaperAnalysisConfig | None = None,
) -> SolutionManifest:
    analysis_config = config or PaperAnalysisConfig()
    nodes: list[ManifestNode] = []
    resource_by_capability = {
        "paper.chunk-understand": ("block_classifier", PAPER_BLOCK_CLASSIFIER.ref),
        "paper.section-analyze": ("section_analysis", PAPER_SECTION_ANALYSIS.ref),
        "paper.relation-analyze": ("relation_classifier", PAPER_RELATION_CLASSIFIER.ref),
        "paper.synthesize": ("synthesis", PAPER_SYNTHESIS.ref),
    }
    for index, capability_id in enumerate(PAPER_CAPABILITY_CHAIN, start=1):
        capability = catalog.require(capability_id, "1.0.0")
        binding = resource_by_capability.get(capability_id)
        resource_bindings = {binding[0]: binding[1]} if binding else {}
        nodes.append(
            ManifestNode(
                id=_paper_node_id(index, capability_id),
                capability={
                    "id": capability.id,
                    "version": capability.version,
                    "content_sha256": capability.content_sha256,
                },
                config=(
                    analysis_config.model_dump(mode="json")
                    if capability_id.startswith("paper.")
                    else {}
                ),
                timeout_seconds=capability.execution_profile.hard_timeout_seconds,
                retry=capability.retry,
                approval=ApprovalPolicy(required=False),
                allowed_capabilities=[] if capability.kind is CapabilityKind.AGENT else None,
                resource_bindings=resource_bindings,
            )
        )
    policy_ref = VersionedResourceRef(
        id="paper.knowledge-policy",
        version="1.0.0",
        content_sha256=content_sha256(
            {
                "max_evidence_links": 3,
                "require_source_reference": True,
                "low_confidence_requires_review": True,
            }
        ),
    )
    knowledge_node = next(node for node in nodes if node.capability.id == "paper.knowledge-build")
    knowledge_node.resource_bindings["knowledge_rules"] = policy_ref
    return SolutionManifest(
        id="paper-analysis-standard",
        version=solution_version,
        name="Traceable Paper Analysis",
        description=(
            "Fixed ten-stage paper analysis chain with versioned model resources, evidence links, "
            "lineage, deterministic fallback, and workspace-scoped exports."
        ),
        entrypoints=[
            ManifestEntrypoint(
                name="main",
                input_schema_ref="inline://paper-analysis/input",
                output_schema_ref="inline://paper-analysis/output",
                start_nodes=[nodes[0].id],
            )
        ],
        nodes=nodes,
        edges=[
            ManifestEdge(source=source.id, target=target.id) for source, target in pairwise(nodes)
        ],
        model_profile_refs=paper_model_resource_refs(),
        policy_refs=[policy_ref],
        business_blocks=[
            BusinessBlockSpec(
                id="paper_ingestion",
                display_name="Paper ingestion",
                goal="Validate and ingest a customer paper while preserving source identity.",
                description="Secure source ingest and deterministic structure parsing.",
                node_ids=_nodes_for_capabilities(
                    nodes,
                    {
                        "artifact.bind",
                        "artifact.inspect",
                        "document.extract",
                        "paper.ingest",
                        "paper.structure-parse",
                    },
                ),
                input_schema_ref="inline://paper-analysis/input",
                output_schema_ref="inline://paper-analysis/structured-source",
                configurable_fields=[
                    "/analysis_goal",
                    "/output_language",
                    "/analysis_depth",
                ],
                execution_mode="static",
            ),
            BusinessBlockSpec(
                id="semantic_analysis",
                display_name="Semantic analysis",
                goal="Understand chunks, sections, and grounded relations.",
                description="Chunk, section, and relation understanding.",
                node_ids=_nodes_for_capabilities(
                    nodes,
                    {
                        "paper.chunk-understand",
                        "paper.section-analyze",
                        "paper.relation-analyze",
                    },
                ),
                input_schema_ref="inline://paper-analysis/structured-source",
                output_schema_ref="inline://paper-analysis/semantic-understanding",
                configurable_fields=[
                    "/output_language",
                    "/analysis_depth",
                    "/enable_block_llm",
                    "/enable_section_llm",
                    "/enable_relation_llm",
                    "/confidence_threshold",
                ],
                execution_mode="dynamic",
            ),
            BusinessBlockSpec(
                id="knowledge_evidence",
                display_name="Knowledge and evidence",
                goal="Build evidence-bounded knowledge and a complete lineage graph.",
                description="Extraction, evidence-bounded knowledge, and lineage graph.",
                node_ids=_nodes_for_capabilities(
                    nodes,
                    {
                        "paper.extraction-build",
                        "paper.knowledge-build",
                        "paper.graph-build",
                    },
                ),
                input_schema_ref="inline://paper-analysis/semantic-understanding",
                output_schema_ref="inline://paper-analysis/knowledge-evidence",
                configurable_fields=[
                    "/output_language",
                    "/analysis_depth",
                    "/enable_knowledge_llm",
                    "/confidence_threshold",
                    "/max_evidence_links",
                ],
                execution_mode="dynamic",
            ),
            BusinessBlockSpec(
                id="result_delivery",
                display_name="Result delivery",
                goal="Synthesize grounded findings and export immutable artifacts.",
                description="Grounded synthesis and artifact export.",
                node_ids=_nodes_for_capabilities(nodes, {"paper.synthesize", "paper.export"}),
                input_schema_ref="inline://paper-analysis/knowledge-evidence",
                output_schema_ref="inline://paper-analysis/output",
                configurable_fields=[
                    "/output_language",
                    "/analysis_depth",
                    "/enable_knowledge_llm",
                ],
                execution_mode="static",
            ),
        ],
    )


def build_literature_paper_manifest(
    catalog: CapabilityCatalog,
    *,
    solution_version: str = "1.0.0",
    config: PaperAnalysisConfig | None = None,
) -> SolutionManifest:
    """Compose controlled literature discovery with the fixed paper analysis chain.

    Provider adapters materialize candidate full text before this workflow
    starts. The Algorithm plane therefore selects governed artifacts instead
    of accepting arbitrary local paths or fetch URLs.
    """
    standard = build_standard_paper_manifest(
        catalog,
        solution_version=solution_version,
        config=config,
    )
    acquisition_nodes: list[ManifestNode] = []
    for node_id, capability_id in (
        ("literature_catalog_query", "literature.catalog-query"),
        ("literature_fulltext_resolve", "literature.fulltext-resolve"),
    ):
        capability = catalog.require(capability_id, "1.0.0")
        acquisition_nodes.append(
            ManifestNode(
                id=node_id,
                capability={
                    "id": capability.id,
                    "version": capability.version,
                    "content_sha256": capability.content_sha256,
                },
                config={},
                timeout_seconds=capability.execution_profile.hard_timeout_seconds,
                retry=capability.retry,
                approval=ApprovalPolicy(required=False),
            )
        )
    nodes = [*acquisition_nodes, *standard.nodes]
    acquisition_block = BusinessBlockSpec(
        id="literature_acquisition",
        display_name="Literature acquisition",
        goal=(
            "Select a governed full-text artifact from a connector-provided literature catalog."
        ),
        description=(
            "Deterministic catalog filtering and full-text selection. "
            "Provider lookup, URL fetching, "
            "and artifact materialization remain outside the Algorithm worker trust boundary."
        ),
        node_ids=[node.id for node in acquisition_nodes],
        input_schema_ref="inline://literature-paper/input",
        output_schema_ref="inline://literature-paper/materialized-source",
        configurable_fields=[],
        execution_mode="static",
    )
    return standard.model_copy(
        update={
            "id": "literature-paper-analysis",
            "name": "Governed Literature Paper Analysis",
            "description": (
                "Controlled literature catalog selection followed by the immutable, "
                "traceable paper analysis chain."
            ),
            "entrypoints": [
                ManifestEntrypoint(
                    name="main",
                    input_schema_ref="inline://literature-paper/input",
                    output_schema_ref="inline://paper-analysis/output",
                    start_nodes=[acquisition_nodes[0].id],
                )
            ],
            "nodes": nodes,
            "edges": [
                ManifestEdge(source=source.id, target=target.id)
                for source, target in pairwise(nodes)
            ],
            "business_blocks": [acquisition_block, *standard.business_blocks],
        }
    )


def build_section_paper_manifest(
    catalog: CapabilityCatalog,
    *,
    solution_version: str = "1.0.0",
    config: PaperAnalysisConfig | None = None,
) -> SolutionManifest:
    analysis_config = config or PaperAnalysisConfig()
    resource_by_capability = {
        "paper.chunk-understand": ("block_classifier", PAPER_BLOCK_CLASSIFIER.ref),
        "paper.section-analyze": ("section_analysis", PAPER_SECTION_ANALYSIS.ref),
        "paper.section-synthesize": ("synthesis", PAPER_SYNTHESIS.ref),
    }
    nodes: list[ManifestNode] = []
    for index, capability_id in enumerate(PAPER_SECTION_CAPABILITY_CHAIN, start=1):
        capability = catalog.require(capability_id, "1.0.0")
        binding = resource_by_capability.get(capability_id)
        nodes.append(
            ManifestNode(
                id=_paper_node_id(index, capability_id),
                capability={
                    "id": capability.id,
                    "version": capability.version,
                    "content_sha256": capability.content_sha256,
                },
                config=(
                    analysis_config.model_dump(mode="json")
                    if capability_id.startswith("paper.")
                    else {}
                ),
                timeout_seconds=capability.execution_profile.hard_timeout_seconds,
                retry=capability.retry,
                approval=ApprovalPolicy(required=False),
                allowed_capabilities=[] if capability.kind is CapabilityKind.AGENT else None,
                resource_bindings={binding[0]: binding[1]} if binding else {},
            )
        )
    return SolutionManifest(
        id="paper-section-analysis",
        version=solution_version,
        name="Paper Structure and Section Analysis",
        description=(
            "Six-stage paper analysis chain that intentionally excludes knowledge extraction, "
            "evidence lineage, and knowledge graph construction."
        ),
        entrypoints=[
            ManifestEntrypoint(
                name="main",
                input_schema_ref="inline://paper-analysis/input",
                output_schema_ref="inline://paper-analysis/output",
                start_nodes=[nodes[0].id],
            )
        ],
        nodes=nodes,
        edges=[
            ManifestEdge(source=source.id, target=target.id) for source, target in pairwise(nodes)
        ],
        model_profile_refs=[
            PAPER_BLOCK_CLASSIFIER.ref,
            PAPER_SECTION_ANALYSIS.ref,
            PAPER_SYNTHESIS.ref,
        ],
        business_blocks=[
            BusinessBlockSpec(
                id="paper_ingestion",
                display_name="Paper ingestion",
                goal="Validate and ingest a customer paper while preserving source identity.",
                description="Secure source ingest and deterministic structure parsing.",
                node_ids=_nodes_for_capabilities(
                    nodes,
                    {
                        "artifact.bind",
                        "artifact.inspect",
                        "document.extract",
                        "paper.ingest",
                        "paper.structure-parse",
                    },
                ),
                input_schema_ref="inline://paper-analysis/input",
                output_schema_ref="inline://paper-analysis/structured-source",
                configurable_fields=[
                    "/analysis_goal",
                    "/output_language",
                    "/analysis_depth",
                ],
                execution_mode="static",
            ),
            BusinessBlockSpec(
                id="semantic_analysis",
                display_name="Structure and section analysis",
                goal="Understand paper chunks and analyze each section.",
                description="Chunk understanding and section-level findings.",
                node_ids=_nodes_for_capabilities(
                    nodes,
                    {"paper.chunk-understand", "paper.section-analyze"},
                ),
                input_schema_ref="inline://paper-analysis/structured-source",
                output_schema_ref="inline://paper-analysis/semantic-understanding",
                configurable_fields=[
                    "/output_language",
                    "/analysis_depth",
                    "/enable_block_llm",
                    "/enable_section_llm",
                    "/confidence_threshold",
                ],
                execution_mode="dynamic",
            ),
            BusinessBlockSpec(
                id="result_delivery",
                display_name="Section report delivery",
                goal="Synthesize section findings and export the report.",
                description="Section-focused synthesis and artifact export.",
                node_ids=_nodes_for_capabilities(
                    nodes,
                    {"paper.section-synthesize", "paper.export"},
                ),
                input_schema_ref="inline://paper-analysis/semantic-understanding",
                output_schema_ref="inline://paper-analysis/output",
                configurable_fields=[
                    "/output_language",
                    "/analysis_depth",
                    "/enable_section_llm",
                ],
                execution_mode="static",
            ),
        ],
    )
