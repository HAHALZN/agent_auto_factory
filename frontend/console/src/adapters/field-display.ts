// Compatibility labels for drafts and decisions persisted before field metadata
// was added to CapabilitySpec schemas. New responses use server-provided labels.
const legacyLabels: Record<string, string> = {
  artifact_payload: '内部文件内容',
  artifact_ref: '文件引用',
  artifact_profile: '文件检查结果',
  document_content: '文档内容',
  message: '用户消息',
  file_profile: '文件信息',
  extracted_content: '提取后的文档内容',
  literature_catalog: '文献目录',
  literature_query: '文献检索条件',
  literature_selection: '文献选择条件',
  literature_page: '候选文献列表',
  literature_record: '文献元数据',
  literature_fulltext_source: '文献全文来源',
  literature_question: '论文问题',
  literature_evidence_context: '论文证据上下文',
  keyword_rows: '检索关键词组合',
  pubmed_query_plans: 'PubMed 检索计划',
  pubmed_query: 'PubMed 查询条件',
  pubmed_search: 'PubMed 检索记录',
  pubmed_pmids: 'PubMed 文献编号',
  pubmed_records: 'PubMed 文献元数据',
  oa_candidates: '开放全文候选',
  oa_candidate: '选定的开放全文',
  oa_download: '论文下载结果',
  pdf_validation: 'PDF 校验结果',
  prompt: '生成要求',
  schema: '结果结构',
  structured_output: '结构化生成结果',
  candidate: '待校验结果',
  assertions: '业务校验规则',
  evaluation: '质量校验结果',
  paper_config: '论文分析配置',
  paper_identity: '论文身份信息',
  raw_content_units: '论文原始内容单元',
  paper_sections: '论文章节',
  paper_chunks: '论文片段',
  chunk_understandings: '论文片段理解结果',
  section_analyses: '论文章节分析',
  chunk_relations: '论文内容关系',
  extraction_units: '论文证据提取项',
  evidence_links: '证据链接',
  knowledge_statements: '论文知识陈述',
  lineage_dag: '知识溯源图',
  structured_paper_analysis: '结构化论文分析报告',
  paper_export: '论文分析交付文件',
  result: '最终结果',
}

export function fieldLabel(key: string): string {
  return legacyLabels[key] ?? key
}

export function decisionFieldKey(value: unknown): string | null {
  if (typeof value === 'string') return value
  if (Array.isArray(value) && value.length === 1 && typeof value[0] === 'string') return value[0]
  return null
}
