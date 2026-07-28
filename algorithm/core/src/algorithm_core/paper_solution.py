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
)

PAPER_SECTION_CAPABILITY_CHAIN = (
    "artifact.bind",
    "artifact.inspect",
    "document.extract",
    "paper.normalize",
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


_BUSINESS_BLOCK_ZH_CN: dict[str, dict[str, str]] = {
    "document_preparation": {
        "display_name": "文件准备",
        "goal": "对客户提供的文档完成一次绑定、检查和内容提取。",
        "description": "执行共享工件校验，并按文件格式提取文档内容。",
    },
    "paper_normalization": {
        "display_name": "论文标准化",
        "goal": "将提取内容标准化为可追溯的论文单元和章节。",
        "description": "生成论文标识、来源单元、章节以及受控文本分块。",
    },
    "semantic_analysis": {
        "display_name": "语义分析",
        "goal": "理解论文分块、章节及其有依据的关系。",
        "description": "完成分块理解、章节分析和关系分析。",
    },
    "knowledge_evidence": {
        "display_name": "知识与证据构建",
        "goal": "构建受证据约束的知识及完整的溯源图。",
        "description": "完成信息抽取、知识构建以及证据溯源图构建。",
    },
    "result_delivery": {
        "display_name": "结果交付",
        "goal": "汇总有证据支撑的结论并导出不可变交付物。",
        "description": "完成基于证据的结果综合与交付物导出。",
    },
    "literature_acquisition": {
        "display_name": "文献获取",
        "goal": "从受治理的文献目录中选择可分析的全文工件。",
        "description": "完成确定性的目录筛选和全文材料选择。",
    },
}


def _business_block_i18n(block_id: str) -> dict[str, dict[str, str]]:
    """Return localized Graph IR copy while keeping English as the source language."""

    localized = _BUSINESS_BLOCK_ZH_CN.get(block_id)
    return {"zh-CN": localized} if localized else {}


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


def _paper_edges(
    nodes: list[ManifestNode],
    *,
    parallel_analysis: bool,
) -> list[ManifestEdge]:
    """Build the fixed paper DAG with explicit parallel semantic branches."""
    if not parallel_analysis:
        return [
            ManifestEdge(source=source.id, target=target.id)
            for source, target in pairwise(nodes)
        ]
    by_capability = {node.capability.id: node.id for node in nodes}

    def edge(source: str, target: str) -> ManifestEdge:
        return ManifestEdge(source=by_capability[source], target=by_capability[target])

    return [
        edge("artifact.bind", "artifact.inspect"),
        edge("artifact.inspect", "document.extract"),
        edge("document.extract", "paper.normalize"),
        edge("paper.normalize", "paper.structure-parse"),
        edge("paper.structure-parse", "paper.chunk-understand"),
        edge("paper.structure-parse", "paper.relation-analyze"),
        edge("paper.chunk-understand", "paper.section-analyze"),
        edge("paper.chunk-understand", "paper.extraction-build"),
        edge("paper.extraction-build", "paper.knowledge-build"),
        edge("paper.relation-analyze", "paper.graph-build"),
        edge("paper.knowledge-build", "paper.graph-build"),
        edge("paper.section-analyze", "paper.synthesize"),
        edge("paper.graph-build", "paper.synthesize"),
        edge("paper.synthesize", "paper.export"),
    ]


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
    parallel_analysis: bool = True,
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
            "Paper analysis DAG with shared document preparation, "
            + ("parallel semantic branches, " if parallel_analysis else "sequential analysis, ")
            + "evidence lineage, deterministic fallback, and workspace-scoped exports."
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
        edges=_paper_edges(nodes, parallel_analysis=parallel_analysis),
        model_profile_refs=paper_model_resource_refs(),
        policy_refs=[policy_ref],
        business_blocks=[
            BusinessBlockSpec(
                id="document_preparation",
                display_name="Document preparation",
                i18n=_business_block_i18n("document_preparation"),
                goal="Bind, inspect, and extract a customer document once.",
                description="Shared artifact validation and format-aware document extraction.",
                node_ids=_nodes_for_capabilities(
                    nodes,
                    {
                        "artifact.bind",
                        "artifact.inspect",
                        "document.extract",
                    },
                ),
                input_schema_ref="inline://paper-analysis/input",
                output_schema_ref="inline://paper-analysis/document-content",
                configurable_fields=[],
                execution_mode="static",
            ),
            BusinessBlockSpec(
                id="paper_normalization",
                display_name="Paper normalization",
                i18n=_business_block_i18n("paper_normalization"),
                goal="Normalize extracted content into traceable paper units and sections.",
                description="Paper identity, source units, sections, and bounded chunks.",
                node_ids=_nodes_for_capabilities(
                    nodes,
                    {"paper.normalize", "paper.structure-parse"},
                ),
                input_schema_ref="inline://paper-analysis/document-content",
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
                i18n=_business_block_i18n("semantic_analysis"),
                goal="Understand chunks, sections, and grounded relations.",
                description=(
                    (
                        "Chunk understanding and relation analysis start in parallel; section "
                        "analysis continues after chunk understanding."
                    )
                    if parallel_analysis
                    else "Chunk, section, and relation analysis execute sequentially."
                ),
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
                i18n=_business_block_i18n("knowledge_evidence"),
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
                i18n=_business_block_i18n("result_delivery"),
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
    parallel_analysis: bool = True,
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
        parallel_analysis=parallel_analysis,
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
        i18n=_business_block_i18n("literature_acquisition"),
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
                ManifestEdge(source=acquisition_nodes[0].id, target=acquisition_nodes[1].id),
                ManifestEdge(source=acquisition_nodes[1].id, target=standard.nodes[0].id),
                *standard.edges,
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
            "Paper section-analysis chain that intentionally excludes knowledge extraction, "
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
                id="document_preparation",
                display_name="Document preparation",
                i18n=_business_block_i18n("document_preparation"),
                goal="Bind, inspect, and extract a customer document once.",
                description="Shared artifact validation and format-aware document extraction.",
                node_ids=_nodes_for_capabilities(
                    nodes,
                    {
                        "artifact.bind",
                        "artifact.inspect",
                        "document.extract",
                    },
                ),
                input_schema_ref="inline://paper-analysis/input",
                output_schema_ref="inline://paper-analysis/document-content",
                configurable_fields=[],
                execution_mode="static",
            ),
            BusinessBlockSpec(
                id="paper_normalization",
                display_name="Paper normalization",
                i18n=_business_block_i18n("paper_normalization"),
                goal="Normalize extracted content into traceable paper units and sections.",
                description="Paper identity, source units, sections, and bounded chunks.",
                node_ids=_nodes_for_capabilities(
                    nodes,
                    {"paper.normalize", "paper.structure-parse"},
                ),
                input_schema_ref="inline://paper-analysis/document-content",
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
                i18n=_business_block_i18n("semantic_analysis"),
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
                i18n=_business_block_i18n("result_delivery"),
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
