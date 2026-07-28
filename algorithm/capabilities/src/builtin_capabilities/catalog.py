from __future__ import annotations

from agent_contracts import (
    CapabilityKind,
    CapabilityManifest,
    CapabilityStatus,
    DynamicAgentConfig,
    PaperAnalysisConfig,
    ResourceSlotSpec,
    content_sha256,
)
from agent_contracts.capabilities import CapabilityExecutionProfile


def builtin_manifests() -> list[CapabilityManifest]:
    manifests = [
        _manifest(
            "artifact.bind",
            CapabilityKind.TOOL,
            requires=["artifact_payload"],
            provides=["artifact_ref"],
            description="Bind an uploaded file to a stable, hash-verified artifact reference.",
            tags=["artifact", "upload", "security"],
        ),
        _manifest(
            "artifact.inspect",
            CapabilityKind.TOOL,
            requires=["artifact_ref", "artifact_payload"],
            provides=["artifact_profile"],
            description="Inspect artifact type, size and content signature before processing.",
            tags=["artifact", "inspection"],
        ),
        _manifest(
            "document.extract",
            CapabilityKind.TOOL,
            requires=["artifact_ref", "artifact_payload"],
            provides=["document_content"],
            description="Extract text, tables and metadata from supported document formats.",
            tags=["document", "extraction"],
        ),
        _manifest(
            "literature.catalog-query",
            CapabilityKind.TOOL,
            requires=["literature_catalog", "literature_query", "literature_selection"],
            provides=["literature_page", "literature_selection"],
            description=(
                "Filter, rank, deduplicate, and paginate connector-provided literature records "
                "without accessing external storage."
            ),
            tags=["literature", "catalog", "retrieval"],
            business_examples=["从受控文献目录中筛选与课题相关的候选论文"],
        ),
        _manifest(
            "literature.fulltext-resolve",
            CapabilityKind.TOOL,
            requires=["literature_page", "literature_selection"],
            provides=["literature_record", "literature_fulltext_source", "artifact_payload"],
            description=(
                "Select a platform-materialized full-text source for a chosen literature record "
                "and hand it to the secure artifact pipeline."
            ),
            tags=["literature", "fulltext", "artifact"],
            business_examples=["为选定论文选择已受控保存的开放全文"],
        ),
        _manifest(
            "literature.evidence-retrieve",
            CapabilityKind.TOOL,
            requires=["structured_paper_analysis", "literature_question"],
            provides=["literature_evidence_context"],
            description=(
                "Retrieve a bounded, source-grounded context from a completed paper analysis "
                "by expanding relevant chunk relations."
            ),
            tags=["literature", "evidence", "rag"],
            business_examples=["基于论文证据链检索可用于问答的原文片段"],
        ),
        *_literature_acquisition_manifests(),
        _manifest(
            "file.inspect",
            CapabilityKind.TOOL,
            requires=["message", "artifact_payload"],
            provides=["message", "artifact_payload", "file_profile"],
        ),
        _manifest(
            "document.text-extract",
            CapabilityKind.TOOL,
            requires=["message", "artifact_payload", "file_profile"],
            provides=["message", "extracted_content"],
        ),
        _manifest(
            "mronj.profile-extract",
            CapabilityKind.AGENT,
            requires=["message"],
            provides=["patient_profile"],
        ),
        _manifest(
            "mronj.profile-extract",
            CapabilityKind.AGENT,
            version="1.0.1",
            executor_ref="mronj.profile-extract.v1.0.1",
            requires=["message"],
            provides=["patient_profile"],
        ),
        _manifest(
            "structured-data.validate",
            CapabilityKind.TOOL,
            requires=["patient_profile"],
            provides=["patient_profile", "profile_validation"],
        ),
        _manifest(
            "mronj.risk-score",
            CapabilityKind.TOOL,
            requires=["patient_profile", "profile_validation"],
            provides=["patient_profile", "profile_validation", "risk_assessment"],
        ),
        _manifest(
            "mronj.consultation-generate",
            CapabilityKind.AGENT,
            requires=["patient_profile", "risk_assessment"],
            provides=[
                "patient_profile",
                "profile_validation",
                "risk_assessment",
                "consultation",
                "degraded",
                "generation_mode",
            ],
        ),
        _manifest(
            "response.compose",
            CapabilityKind.TASK,
            requires=["patient_profile", "profile_validation", "risk_assessment", "consultation"],
            provides=["result"],
        ),
        _manifest(
            "llm.structured-generate",
            CapabilityKind.AGENT,
            requires=["prompt", "schema"],
            provides=["structured_output"],
        ),
        _manifest(
            "evaluation.schema-validity",
            CapabilityKind.EVALUATOR,
            requires=["candidate", "schema"],
            provides=["evaluation"],
        ),
        _manifest(
            "evaluation.rule-assertion",
            CapabilityKind.EVALUATOR,
            requires=["candidate", "assertions"],
            provides=["evaluation"],
        ),
        _manifest(
            "control.dynamic-agent",
            CapabilityKind.AGENT,
            requires=[],
            provides=[],
            description="在锁定的原子能力白名单内动态选择下一步并完成目标",
            tags=["动态规划", "agent", "编排"],
            business_examples=["根据当前处理结果灵活选择下一项能力"],
            config_schema=DynamicAgentConfig.model_json_schema(),
        ),
        *_paper_manifests(),
    ]
    return [
        manifest.model_copy(update={"content_sha256": content_sha256(manifest)})
        for manifest in manifests
    ]


def _manifest(
    capability_id: str,
    kind: CapabilityKind,
    *,
    version: str = "1.0.0",
    executor_ref: str | None = None,
    requires: list[str],
    provides: list[str],
    description: str | None = None,
    tags: list[str] | None = None,
    business_examples: list[str] | None = None,
    config_schema: dict[str, object] | None = None,
    customer_overridable_fields: list[str] | None = None,
    resource_slots: list[ResourceSlotSpec] | None = None,
    execution_profile: CapabilityExecutionProfile | None = None,
) -> CapabilityManifest:
    return CapabilityManifest(
        id=capability_id,
        version=version,
        owner="platform",
        kind=kind,
        status=CapabilityStatus.STABLE,
        display_name=capability_id.replace(".", " ").title(),
        description=description or f"Built-in {capability_id} capability",
        tags=tags or capability_id.split("."),
        business_examples=business_examples or [],
        input_schema=_state_schema(requires),
        output_schema=_state_schema(provides),
        config_schema=config_schema
        or {"type": "object", "properties": {}, "additionalProperties": False},
        customer_overridable_fields=customer_overridable_fields or [],
        resource_slots=resource_slots or [],
        executor_ref=executor_ref or capability_id,
        requires=requires,
        provides=provides,
        idempotency="inherent",
        quality_gates=[],
        execution_profile=execution_profile or CapabilityExecutionProfile(),
    )


def _state_schema(required: list[str]) -> dict[str, object]:
    return {
        "type": "object",
        "properties": {name: {} for name in required},
        "required": required,
        "additionalProperties": True,
    }


def _literature_acquisition_manifests() -> list[CapabilityManifest]:
    external = CapabilityExecutionProfile(
        p50_seconds=2,
        p95_seconds=30,
        hard_timeout_seconds=90,
        resource_type="io",
        scheduling="background",
    )
    download = CapabilityExecutionProfile(
        p50_seconds=5,
        p95_seconds=60,
        hard_timeout_seconds=120,
        resource_type="io",
        scheduling="background",
    )
    definitions = [
        (
            "literature.keyword-plan-build",
            CapabilityKind.TASK,
            ["keyword_rows"],
            ["pubmed_query_plans"],
            "Normalize keyword rows into independent PubMed query plans; "
            "fan-out remains graph-owned.",
            external,
        ),
        (
            "literature.pubmed-search",
            CapabilityKind.TOOL,
            ["pubmed_query"],
            ["pubmed_search", "pubmed_pmids"],
            "Search PubMed ESearch with bounded result pages and traceable query metadata.",
            external,
        ),
        (
            "literature.pubmed-fetch-metadata",
            CapabilityKind.TOOL,
            ["pubmed_pmids"],
            ["pubmed_records"],
            "Fetch normalized PubMed metadata for a bounded PMID batch.",
            external,
        ),
        (
            "literature.catalog-merge",
            CapabilityKind.TASK,
            ["literature_catalog", "pubmed_records"],
            ["literature_catalog"],
            "Merge PubMed records by normalized DOI or PMID without accessing connector storage.",
            external,
        ),
        (
            "literature.oa-resolve",
            CapabilityKind.TOOL,
            ["pubmed_records"],
            ["oa_candidates"],
            "Resolve legally available full-text PDF candidates through Unpaywall "
            "without downloading them.",
            external,
        ),
        (
            "literature.oa-download",
            CapabilityKind.TOOL,
            ["oa_candidate"],
            ["artifact_payload", "literature_fulltext_source", "oa_download"],
            "Download one Unpaywall-approved open-access PDF into the run artifact workspace.",
            download,
        ),
        (
            "literature.pdf-validate",
            CapabilityKind.TOOL,
            ["artifact_payload"],
            ["pdf_validation"],
            "Verify a materialized PDF is readable before paper analysis begins.",
            external,
        ),
    ]
    return [
        _manifest(
            capability_id,
            kind,
            requires=requires,
            provides=provides,
            description=description,
            tags=["literature", "pubmed", capability_id.rsplit(".", 1)[-1]],
            business_examples=["检索 PubMed、筛选合法开放全文并进入可追溯论文分析流程"],
            execution_profile=profile,
        )
        for capability_id, kind, requires, provides, description, profile in definitions
    ]


def _paper_manifests() -> list[CapabilityManifest]:
    config_schema = PaperAnalysisConfig.model_json_schema()
    background = CapabilityExecutionProfile(
        p50_seconds=3,
        p95_seconds=30,
        hard_timeout_seconds=300,
        resource_type="mixed",
        scheduling="background",
    )
    model = CapabilityExecutionProfile(
        p50_seconds=2,
        p95_seconds=20,
        hard_timeout_seconds=180,
        resource_type="model",
        scheduling="either",
    )
    definitions = [
        (
            "paper.ingest",
            CapabilityKind.TOOL,
            ["artifact_payload"],
            ["paper_config", "paper_identity", "raw_content_units"],
            "Ingest an uploaded paper into traceable raw content units.",
            [],
            background,
        ),
        (
            "paper.structure-parse",
            CapabilityKind.TOOL,
            ["paper_identity", "raw_content_units", "paper_config"],
            ["paper_sections", "paper_chunks"],
            "Parse sections and bounded chunks while preserving source references.",
            [],
            background,
        ),
        (
            "paper.chunk-understand",
            CapabilityKind.AGENT,
            ["paper_chunks", "paper_config"],
            ["chunk_understandings"],
            "Produce grounded chunk summaries, concepts, claims, methods, and entities.",
            [
                ResourceSlotSpec(
                    name="block_classifier",
                    resource_type="model",
                    description="Versioned block-classification prompt and schema",
                    customer_versionable=True,
                )
            ],
            model,
        ),
        (
            "paper.section-analyze",
            CapabilityKind.AGENT,
            ["paper_sections", "paper_chunks", "chunk_understandings", "paper_config"],
            ["section_analyses"],
            "Analyze the purpose, findings, and limitations of each paper section.",
            [
                ResourceSlotSpec(
                    name="section_analysis",
                    resource_type="model",
                    description="Versioned section-analysis prompt and schema",
                    customer_versionable=True,
                )
            ],
            model,
        ),
        (
            "paper.section-synthesize",
            CapabilityKind.AGENT,
            [
                "paper_identity",
                "paper_sections",
                "paper_chunks",
                "chunk_understandings",
                "section_analyses",
                "paper_config",
            ],
            ["structured_paper_analysis"],
            "Synthesize a section-focused paper report without knowledge extraction or lineage.",
            [
                ResourceSlotSpec(
                    name="synthesis",
                    resource_type="model",
                    description="Versioned section-focused synthesis prompt and schema",
                    customer_versionable=True,
                )
            ],
            model,
        ),
        (
            "paper.relation-analyze",
            CapabilityKind.AGENT,
            ["paper_chunks", "paper_config"],
            ["chunk_relations"],
            "Classify grounded relations between paper chunks.",
            [
                ResourceSlotSpec(
                    name="relation_classifier",
                    resource_type="model",
                    description="Versioned relation-classification prompt and schema",
                    customer_versionable=True,
                )
            ],
            model,
        ),
        (
            "paper.extraction-build",
            CapabilityKind.TASK,
            ["paper_chunks", "chunk_understandings", "paper_config"],
            ["extraction_units", "evidence_links"],
            "Build typed extraction units and one-to-three evidence links.",
            [],
            background,
        ),
        (
            "paper.knowledge-build",
            CapabilityKind.AGENT,
            ["extraction_units", "paper_config"],
            ["knowledge_statements"],
            "Build evidence-bounded knowledge statements with review flags.",
            [
                ResourceSlotSpec(
                    name="knowledge_rules",
                    resource_type="policy",
                    description="Workspace-specific extraction and knowledge rules",
                    customer_versionable=True,
                )
            ],
            model,
        ),
        (
            "paper.graph-build",
            CapabilityKind.TASK,
            [
                "paper_identity",
                "raw_content_units",
                "paper_chunks",
                "chunk_relations",
                "extraction_units",
                "evidence_links",
                "knowledge_statements",
            ],
            ["lineage_dag"],
            "Build an acyclic lineage graph from extraction, knowledge, and relations.",
            [],
            background,
        ),
        (
            "paper.synthesize",
            CapabilityKind.AGENT,
            [
                "paper_identity",
                "paper_sections",
                "paper_chunks",
                "chunk_understandings",
                "chunk_relations",
                "extraction_units",
                "evidence_links",
                "knowledge_statements",
                "lineage_dag",
                "paper_config",
            ],
            ["structured_paper_analysis"],
            "Synthesize the final quality-scored analysis without invoking capabilities.",
            [
                ResourceSlotSpec(
                    name="synthesis",
                    resource_type="model",
                    description="Versioned grounded-synthesis prompt and schema",
                    customer_versionable=True,
                )
            ],
            model,
        ),
        (
            "paper.export",
            CapabilityKind.TOOL,
            ["structured_paper_analysis"],
            ["paper_export", "result"],
            "Export JSON, JSONL, and Markdown artifacts from structured analysis.",
            [],
            background,
        ),
    ]
    manifests: list[CapabilityManifest] = []
    for (
        capability_id,
        kind,
        requires,
        provides,
        description,
        resource_slots,
        profile,
    ) in definitions:
        overridable = [
            "/analysis_goal",
            "/output_language",
            "/analysis_depth",
            "/enable_block_llm",
            "/enable_section_llm",
            "/enable_relation_llm",
            "/enable_knowledge_llm",
            "/confidence_threshold",
            "/max_evidence_links",
        ]
        manifests.append(
            _manifest(
                capability_id,
                kind,
                requires=requires,
                provides=provides,
                description=description,
                tags=["paper", "knowledge", capability_id.rsplit(".", 1)[-1]],
                business_examples=["将客户上传的论文转换为可追溯的结构化知识与证据链"],
                config_schema=config_schema,
                customer_overridable_fields=overridable,
                resource_slots=resource_slots,
                execution_profile=profile,
            )
        )
    return manifests
