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
    "literature.record-select": CapabilityLocalizedText(
        display_name="选择候选文献",
        description="从检索结果中选择论文；未指定时使用排序第一的候选。",
        business_examples=["从候选论文列表中选择要分析的论文"],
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
    "literature.pubmed-plan-select": CapabilityLocalizedText(
        display_name="选择 PubMed 检索计划",
        description="从生成的检索计划中选择一项执行；未指定时使用第一项。",
        business_examples=["执行批量检索计划中的一个查询"],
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
    "literature.oa-select": CapabilityLocalizedText(
        display_name="选择开放全文",
        description="从开放全文候选中选择下载来源；未指定时使用第一项。",
        business_examples=["选择一个开放访问 PDF 来源"],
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


# Field names remain stable English identifiers in Graph IR.  These annotations are
# presentation metadata used by the planner and clients; they never participate in
# data binding or runtime execution.
_ZH_CN_FIELD_TEXT: dict[str, tuple[str, str, str]] = {
    "artifact_payload": ("内部文件内容", "供后续文件处理节点读取的内部数据。", "intermediate"),
    "artifact_ref": ("文件引用", "可安全访问且经过校验的文件引用。", "intermediate"),
    "artifact_profile": ("文件检查结果", "文件类型、大小和内容特征检查结果。", "deliverable"),
    "document_content": ("文档内容", "从文件中提取的正文、表格和元数据。", "deliverable"),
    "message": ("用户消息", "用户输入的任务说明或对话内容。", "intermediate"),
    "file_profile": ("文件信息", "上传文件的类型和基本特征。", "deliverable"),
    "extracted_content": ("提取后的文档内容", "从上传文档中提取的可处理文本。", "deliverable"),
    "literature_catalog": ("文献目录", "已接入平台并经过治理的文献记录集合。", "deliverable"),
    "literature_query": ("文献检索条件", "检索关键词、筛选条件和排序要求。", "intermediate"),
    "literature_selection": ("文献选择条件", "当前选择的文献或分页选择信息。", "intermediate"),
    "literature_page": ("候选文献列表", "符合条件并经过排序的候选文献。", "deliverable"),
    "literature_record": (
        "文献元数据",
        "论文标题、作者、期刊、DOI 和摘要等规范化信息。",
        "deliverable",
    ),
    "literature_fulltext_source": (
        "文献全文来源",
        "全文地址、开放许可和来源信息。",
        "intermediate",
    ),
    "literature_question": ("论文问题", "需要依据论文证据回答的问题。", "intermediate"),
    "literature_evidence_context": (
        "论文证据上下文",
        "与问题相关且可追溯到原文的证据片段。",
        "deliverable",
    ),
    "keyword_rows": ("检索关键词组合", "用户提供的一组文献检索关键词。", "intermediate"),
    "pubmed_query_plans": (
        "PubMed 检索计划",
        "可独立执行和追踪的 PubMed 查询计划。",
        "deliverable",
    ),
    "pubmed_query": ("PubMed 查询条件", "本次执行的 PubMed 检索式。", "intermediate"),
    "pubmed_search": ("PubMed 检索记录", "检索条件、分页和执行信息。", "deliverable"),
    "pubmed_pmids": ("PubMed 文献编号", "检索命中的 PMID 列表。", "deliverable"),
    "pubmed_records": ("PubMed 文献元数据", "从 PubMed 获取并规范化的论文信息。", "deliverable"),
    "oa_candidates": ("开放全文候选", "可能合法获取的开放访问全文来源。", "deliverable"),
    "oa_candidate": ("选定的开放全文", "准备下载的开放访问全文来源。", "intermediate"),
    "oa_download": ("论文下载结果", "开放访问论文的下载状态和文件信息。", "deliverable"),
    "pdf_validation": ("PDF 校验结果", "论文 PDF 的完整性和可读性检查结果。", "deliverable"),
    "prompt": ("生成要求", "用于约束内容生成的任务说明。", "intermediate"),
    "schema": ("结果结构", "期望结果需要满足的数据结构。", "intermediate"),
    "structured_output": ("结构化生成结果", "符合指定结构的生成内容。", "deliverable"),
    "candidate": ("待校验结果", "需要执行质量检查的候选结果。", "intermediate"),
    "assertions": ("业务校验规则", "结果必须满足的业务断言。", "intermediate"),
    "evaluation": ("质量校验结果", "结构或业务规则的验证结论。", "deliverable"),
    "paper_config": ("论文分析配置", "分析深度、语言和质量阈值等配置。", "intermediate"),
    "paper_identity": ("论文身份信息", "论文标题、作者和来源等身份信息。", "deliverable"),
    "raw_content_units": ("论文原始内容单元", "保留来源位置的规范化论文内容。", "intermediate"),
    "paper_sections": ("论文章节", "识别出的论文结构和章节内容。", "deliverable"),
    "paper_chunks": ("论文片段", "用于分析且保留原文位置的论文片段。", "intermediate"),
    "chunk_understandings": ("论文片段理解结果", "片段中的概念、主张、方法和实体。", "deliverable"),
    "section_analyses": ("论文章节分析", "各章节的目的、发现和局限性。", "deliverable"),
    "chunk_relations": ("论文内容关系", "论文片段之间有证据支持的关系。", "deliverable"),
    "extraction_units": ("论文证据提取项", "从论文片段整理出的类型化事实。", "deliverable"),
    "evidence_links": ("证据链接", "提取项与原文片段之间的可追溯关联。", "deliverable"),
    "knowledge_statements": ("论文知识陈述", "受证据约束并带复核标记的知识结论。", "deliverable"),
    "lineage_dag": ("知识溯源图", "连接论文证据、提取项、知识和关系的溯源图。", "deliverable"),
    "structured_paper_analysis": (
        "结构化论文分析报告",
        "包含研究方法、主要结果、证据和结论的分析报告。",
        "deliverable",
    ),
    "paper_export": (
        "论文分析交付文件",
        "可下载的 JSON、JSONL 或 Markdown 分析文件。",
        "deliverable",
    ),
    "result": ("最终结果", "流程最终对外交付的业务结果。", "deliverable"),
}

_INPUT_FIELD_METADATA: dict[str, dict[str, object]] = {
    "artifact_payload": {
        "type": "object",
        "x-input-role": "runtime_file",
        "x-widget": "file_upload",
        "examples": [{"filename": "paper.pdf", "content_base64": "<由上传控件生成>"}],
    },
    "assertions": {
        "type": "array",
        "x-input-role": "design_config",
        "x-widget": "rule_editor",
        "items": {"type": "object"},
        "examples": [[{"path": "$.result", "operator": "exists"}]],
    },
    "candidate": {
        "x-input-role": "runtime_data",
        "x-widget": "json_editor",
        "examples": [{"result": "待校验的上游结果"}],
    },
    "keyword_rows": {
        "type": "array",
        "x-input-role": "runtime_business",
        "x-widget": "keyword_rows",
        "items": {"oneOf": [{"type": "string"}, {"type": "object"}]},
        "examples": [["chromatography", "filtration"]],
    },
    "literature_catalog": {
        "type": "array",
        "x-input-role": "platform_data",
        "x-widget": "data_source",
        "items": {"type": "object"},
    },
    "literature_query": {
        "type": "object",
        "x-input-role": "runtime_business",
        "x-widget": "literature_query",
        "default": {"search": "", "sort": "relevance", "page": 1, "page_size": 20},
        "examples": [{"search": "蛋白质结构预测", "publication_year": 2025}],
    },
    "literature_question": {
        "type": "string",
        "x-input-role": "runtime_business",
        "x-widget": "textarea",
        "examples": ["本文的核心方法、实验结论和主要局限是什么？"],
    },
    "message": {
        "type": "string",
        "x-input-role": "conversation_context",
        "x-widget": "hidden",
    },
    "prompt": {
        "type": "string",
        "x-input-role": "design_config",
        "x-widget": "textarea",
        "examples": ["根据论文证据生成结构化中文摘要。"],
    },
    "pubmed_query": {
        "type": "object",
        "x-input-role": "runtime_business",
        "x-widget": "pubmed_query",
        "default": {"limit": 20, "sort": "relevance"},
        "examples": [{"term": "large language model", "limit": 20}],
    },
    "schema": {
        "type": "object",
        "x-input-role": "design_config",
        "x-widget": "json_schema_editor",
        "default": {"type": "object", "properties": {}, "additionalProperties": True},
        "examples": [{"type": "object", "properties": {"summary": {"type": "string"}}}],
    },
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
            requires=["literature_catalog", "literature_query"],
            provides=["literature_page"],
            description=(
                "Filter, rank, deduplicate, and paginate connector-provided literature records "
                "without accessing external storage."
            ),
            tags=["literature", "catalog", "retrieval"],
            business_examples=["Filter candidate papers from the governed literature catalog"],
        ),
        _manifest(
            "literature.record-select",
            CapabilityKind.TOOL,
            requires=["literature_page"],
            provides=["literature_selection"],
            description="Select one record from a literature result page.",
            tags=["literature", "selection"],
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
        output_schema=_state_schema(provides, output=True),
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


def _state_schema(required: list[str], *, output: bool = False) -> dict[str, object]:
    properties: dict[str, object] = {}
    for name in required:
        localized = _ZH_CN_FIELD_TEXT.get(name)
        if localized is None:
            properties[name] = {}
            continue
        label, description, output_role = localized
        metadata: dict[str, object] = {
            "title": label,
            "description": description,
        }
        if output:
            metadata["x-output-role"] = output_role
        else:
            metadata.update(_INPUT_FIELD_METADATA.get(name, {"x-input-role": "upstream"}))
        properties[name] = metadata
    return {
        "type": "object",
        "properties": properties,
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
            "literature.pubmed-plan-select",
            CapabilityKind.TOOL,
            ["pubmed_query_plans"],
            ["pubmed_query"],
            "Select one generated PubMed plan for execution.",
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
            "literature.oa-select",
            CapabilityKind.TOOL,
            ["oa_candidates"],
            ["oa_candidate"],
            "Select one open-access candidate for download.",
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
