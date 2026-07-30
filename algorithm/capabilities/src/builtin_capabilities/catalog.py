from __future__ import annotations

from agent_contracts import (
    PaperAnalysisConfig,
    content_sha256,
)

from builtin_capabilities.authoring import (
    BuiltinCapabilityDefinition,
    CapabilityExecutionProfile,
    CapabilityKind,
    CapabilityLocalizedText,
    CapabilityStatus,
    DynamicAgentConfig,
    ResourceSlotSpec,
)

_ZH_CN_CAPABILITY_TEXT: dict[str, CapabilityLocalizedText] = {
    "artifact.bind": CapabilityLocalizedText(
        display_name="接收上传文件",
        description="将上传文件内容转换为后续流程可安全访问的文件引用。",
        business_examples=["接收论文、合同、病历等上传文件"],
    ),
    "artifact.inspect": CapabilityLocalizedText(
        display_name="检查上传文件",
        description="检查文件类型、大小和内容特征，确认文件是否可以继续处理。",
        business_examples=["识别文件格式并拦截不支持的文件"],
    ),
    "document.extract": CapabilityLocalizedText(
        display_name="解析文档内容",
        description="从受支持的文档中提取正文、表格和元数据。",
        business_examples=["读取合同、报告或论文中的文本和表格"],
    ),
    "literature.catalog-query": CapabilityLocalizedText(
        display_name="检索受控文献目录",
        description="在平台已接入的文献目录中筛选、排序和分页展示候选文献。",
        business_examples=["筛选与当前课题相关的候选论文"],
    ),
    "literature.fulltext-resolve": CapabilityLocalizedText(
        display_name="获取受控文献全文",
        description="为已选文献选择平台已保存且可访问的全文来源。",
        business_examples=["将选定论文交给后续全文分析流程"],
    ),
    "literature.evidence-retrieve": CapabilityLocalizedText(
        display_name="检索论文证据",
        description="从已完成的论文分析中检索有来源依据的相关片段。",
        business_examples=["针对问题返回可追溯的论文证据"],
    ),
    "literature.keyword-plan-build": CapabilityLocalizedText(
        display_name="生成文献检索计划",
        description="将关键词组合转换为相互独立、可追踪的 PubMed 查询计划。",
        business_examples=["批量生成可审查的检索式"],
    ),
    "literature.pubmed-search": CapabilityLocalizedText(
        display_name="检索 PubMed",
        description="按限定页数检索 PubMed 并保留查询元数据。",
        business_examples=["根据关键词查找论文编号"],
    ),
    "literature.pubmed-fetch-metadata": CapabilityLocalizedText(
        display_name="获取 PubMed 元数据",
        description="获取并规范化一批 PubMed 论文的元数据。",
        business_examples=["读取论文标题、作者与摘要"],
    ),
    "literature.catalog-merge": CapabilityLocalizedText(
        display_name="合并文献目录",
        description="按 DOI 或 PMID 去重并合并文献记录。",
        business_examples=["融合多批检索结果"],
    ),
    "literature.oa-resolve": CapabilityLocalizedText(
        display_name="解析开放全文来源",
        description="查找合法可用的开放访问 PDF 候选地址。",
        business_examples=["为论文寻找可下载的开放全文"],
    ),
    "literature.oa-download": CapabilityLocalizedText(
        display_name="下载开放论文",
        description="将已确认合法的开放访问 PDF 下载到本次任务的临时文件区。",
        business_examples=["下载论文到本地临时文件"],
    ),
    "literature.pdf-validate": CapabilityLocalizedText(
        display_name="校验论文 PDF",
        description="在分析前确认下载的 PDF 完整且可以读取。",
        business_examples=["拦截损坏或格式错误的论文文件"],
    ),
    "file.inspect": CapabilityLocalizedText(
        display_name="检查文件",
        description="检查对话中上传文件的类型和基本特征。",
        business_examples=["识别论文或文档文件"],
    ),
    "document.text-extract": CapabilityLocalizedText(
        display_name="提取文档文本",
        description="从已检查的文件中提取可处理文本。",
        business_examples=["读取上传文档的正文"],
    ),
    "llm.structured-generate": CapabilityLocalizedText(
        display_name="按结构生成内容",
        description="在既定数据结构约束下生成结构化内容。",
        business_examples=["生成格式固定的摘要、表单或结构化字段"],
    ),
    "evaluation.schema-validity": CapabilityLocalizedText(
        display_name="校验结果结构",
        description="验证候选结果是否满足约定的数据结构和必填字段。",
        business_examples=["阻止格式不正确的结果进入下游系统"],
    ),
    "evaluation.rule-assertion": CapabilityLocalizedText(
        display_name="校验业务规则",
        description="依据明确断言检查结果是否符合关键业务规则。",
        business_examples=["验证高风险场景是否按规则处理"],
    ),
    "control.dynamic-agent": CapabilityLocalizedText(
        display_name="受控动态决策",
        description="在预先锁定的原子能力白名单内，根据当前结果选择下一步操作。",
        business_examples=["处理需要动态判断的复杂业务流程"],
    ),
    "paper.normalize": CapabilityLocalizedText(
        display_name="规范化论文内容",
        description="将通用文档解析结果转换为带来源信息的论文内容单元。",
        business_examples=["将已解析论文整理为可分析的标准结构"],
    ),
    "paper.structure-parse": CapabilityLocalizedText(
        display_name="解析论文结构",
        description="识别章节并将内容切分为可分析的片段，同时保留出处。",
        business_examples=["识别摘要、方法和结果等章节"],
    ),
    "paper.chunk-understand": CapabilityLocalizedText(
        display_name="理解论文片段",
        description="提炼每个片段中的概念、主张、方法和实体，并关联原文证据。",
        business_examples=["抽取可核查的研究事实"],
    ),
    "paper.section-analyze": CapabilityLocalizedText(
        display_name="分析论文章节",
        description="分析各章节的目的、发现和局限性。",
        business_examples=["形成章节级论文解读"],
    ),
    "paper.section-synthesize": CapabilityLocalizedText(
        display_name="生成章节分析报告",
        description="汇总论文结构和章节分析，不构建知识或溯源图。",
        business_examples=["生成轻量论文解读"],
    ),
    "paper.relation-analyze": CapabilityLocalizedText(
        display_name="分析内容关系",
        description="识别论文片段之间有证据支持的关联关系。",
        business_examples=["关联方法、结果和结论"],
    ),
    "paper.extraction-build": CapabilityLocalizedText(
        display_name="构建证据提取项",
        description="将片段理解结果整理为类型化提取项及对应证据链接。",
        business_examples=["沉淀论文中的关键事实"],
    ),
    "paper.knowledge-build": CapabilityLocalizedText(
        display_name="构建可审查知识",
        description="根据提取项生成受证据约束的知识陈述，并标记需要复核的内容。",
        business_examples=["沉淀可信知识卡片"],
    ),
    "paper.graph-build": CapabilityLocalizedText(
        display_name="构建知识溯源图",
        description="将证据、提取项、知识和关系组织成无环溯源图。",
        business_examples=["查看结论的证据链"],
    ),
    "paper.synthesize": CapabilityLocalizedText(
        display_name="生成论文分析报告",
        description="汇总已验证的论文结构、证据和知识，形成质量受控的分析结果。",
        business_examples=["输出带依据的论文分析"],
    ),
    "paper.export": CapabilityLocalizedText(
        display_name="导出论文分析结果",
        description="将结构化分析导出为 JSON、JSONL 或 Markdown 等交付物。",
        business_examples=["下载或交付论文分析报告"],
    ),
}


def builtin_definitions() -> list[BuiltinCapabilityDefinition]:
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
            business_examples=["Filter candidate papers from the governed literature catalog"],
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
            business_examples=["Select a governed open full-text source for a chosen paper"],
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
            business_examples=["Retrieve source-grounded excerpts for paper question answering"],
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
            description=(
                "Select the next step from a fixed atomic-capability allowlist "
                "to complete the goal."
            ),
            tags=["dynamic-planning", "agent", "orchestration"],
            business_examples=[
                "Choose the next permitted capability from the current processing result"
            ],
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
) -> BuiltinCapabilityDefinition:
    return BuiltinCapabilityDefinition(
        id=capability_id,
        version=version,
        owner="platform",
        kind=kind,
        status=CapabilityStatus.STABLE,
        display_name=capability_id.replace(".", " ").title(),
        description=description or f"Built-in {capability_id} capability",
        tags=tags or capability_id.split("."),
        business_examples=business_examples or [],
        i18n=_localized_text(capability_id),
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


def _localized_text(capability_id: str) -> dict[str, CapabilityLocalizedText]:
    localized = _ZH_CN_CAPABILITY_TEXT.get(capability_id)
    return {"zh-CN": localized} if localized is not None else {}


def _state_schema(required: list[str]) -> dict[str, object]:
    return {
        "type": "object",
        "properties": {name: {} for name in required},
        "required": required,
        "additionalProperties": True,
    }


def _literature_acquisition_manifests() -> list[BuiltinCapabilityDefinition]:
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
            business_examples=[
                "Search PubMed and materialize legally available full text for analysis"
            ],
            execution_profile=profile,
        )
        for capability_id, kind, requires, provides, description, profile in definitions
    ]


def _paper_manifests() -> list[BuiltinCapabilityDefinition]:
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
            "paper.normalize",
            CapabilityKind.TOOL,
            ["artifact_ref", "document_content"],
            ["paper_config", "paper_identity", "raw_content_units"],
            "Normalize extracted document content into traceable paper content units.",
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
    manifests: list[BuiltinCapabilityDefinition] = []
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
                business_examples=[
                    "Transform a customer-uploaded paper into traceable structured "
                    "knowledge and evidence"
                ],
                config_schema=config_schema,
                customer_overridable_fields=overridable,
                resource_slots=resource_slots,
                execution_profile=profile,
            )
        )
    return manifests
