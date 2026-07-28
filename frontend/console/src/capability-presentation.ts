import type { CapabilityManifest } from './types'

export type CapabilityPresentation = {
  name: string
  summary: string
  businessUses: string[]
}

const PRESENTATIONS: Record<string, CapabilityPresentation> = {
  'file.inspect': { name: '识别上传文件', summary: '判断文件类型、大小和可处理性，为后续解析选择正确路径。', businessUses: ['检查客户上传文件是否可用', '识别文件格式与基础属性'] },
  'document.text-extract': { name: '提取文档文本', summary: '从已识别的文档中提取可供流程使用的正文内容。', businessUses: ['读取报告、合同或说明文档', '为后续分析提供文本材料'] },
  'mronj.profile-extract': { name: '提取患者风险画像', summary: '从患者描述中提取用药、治疗、口腔情况和风险相关事实。', businessUses: ['整理病历关键信息', '形成风险评估所需画像'] },
  'structured-data.validate': { name: '校验结构化信息', summary: '检查提取出的业务数据是否完整、格式正确且可进入下一步。', businessUses: ['发现缺失或矛盾信息', '阻止不完整数据进入风险计算'] },
  'mronj.risk-score': { name: '计算颌骨坏死风险', summary: '依据患者画像和校验结果生成可追溯的 MRONJ 风险等级。', businessUses: ['识别高风险患者', '输出风险因素和风险等级'] },
  'mronj.consultation-generate': { name: '生成会诊建议', summary: '结合风险评估生成面向临床协作的会诊建议与注意事项。', businessUses: ['辅助生成会诊草稿', '提示需要进一步确认的临床问题'] },
  'response.compose': { name: '整理最终业务结果', summary: '将流程中的结构化结果组合为统一、可展示的最终输出。', businessUses: ['输出完整评估结果', '为页面或下游系统提供统一数据'] },
  'llm.structured-generate': { name: '按结构生成内容', summary: '在既定 Schema 约束下生成结构化内容，而不是自由文本。', businessUses: ['生成格式固定的摘要或表单', '将自然语言转换为结构化字段'] },
  'evaluation.schema-validity': { name: '校验结果结构', summary: '验证候选结果是否满足约定的数据结构和必填字段。', businessUses: ['发现输出格式问题', '保证下游接口可稳定消费'] },
  'evaluation.rule-assertion': { name: '校验业务规则', summary: '依据明确断言检查结果是否符合关键业务规则。', businessUses: ['验证高风险场景处理是否正确', '执行回归与安全规则检查'] },
  'control.dynamic-agent': { name: '受控动态决策', summary: '在预先锁定的能力白名单内，根据当前结果选择下一步操作。', businessUses: ['处理需要动态判断的复杂流程', '在不改变主流程的前提下灵活选择后续步骤'] },
  'paper.ingest': { name: '接收并整理论文', summary: '将上传论文转换为带来源信息的原始内容单元。', businessUses: ['接收论文或研究材料', '建立可追溯的原始内容'] },
  'paper.structure-parse': { name: '解析论文结构', summary: '识别章节并将内容切分为可分析的片段，同时保留出处。', businessUses: ['识别摘要、方法、结果等章节', '为精细分析准备内容片段'] },
  'paper.chunk-understand': { name: '理解论文片段', summary: '提炼每个片段中的概念、主张、方法和实体，并关联原文证据。', businessUses: ['快速了解论文重点', '抽取可核查的研究事实'] },
  'paper.section-analyze': { name: '分析论文章节', summary: '分析各章节的目的、发现和局限性。', businessUses: ['形成章节级解读', '定位研究结论与局限'] },
  'paper.section-synthesize': { name: '生成章节分析报告', summary: '只汇总论文结构和章节分析，不构建知识、证据链或溯源图。', businessUses: ['生成轻量论文解读', '输出不包含知识解析的章节报告'] },
  'paper.relation-analyze': { name: '分析内容关系', summary: '识别论文不同内容片段之间有证据支持的关联关系。', businessUses: ['关联方法、结果与结论', '构建可解释的知识关系'] },
  'paper.extraction-build': { name: '构建证据提取项', summary: '将片段理解结果整理为类型化提取项及对应证据链接。', businessUses: ['沉淀论文中的关键事实', '保证每个结论可回溯到原文'] },
  'paper.knowledge-build': { name: '构建可审查知识', summary: '根据提取项生成受证据约束的知识陈述，并标记需要复核的内容。', businessUses: ['沉淀可信知识卡片', '将低置信度内容送入人工复核'] },
  'paper.graph-build': { name: '构建知识溯源图', summary: '将证据、提取项、知识和关系组织成无环溯源图。', businessUses: ['查看结论的证据链', '审计知识如何从原文产生'] },
  'paper.synthesize': { name: '生成论文分析报告', summary: '汇总已验证的论文结构、证据和知识，形成质量受控的分析结果。', businessUses: ['输出论文解读', '生成带依据的研究分析'] },
  'paper.export': { name: '导出论文分析结果', summary: '将结构化分析导出为 JSON、JSONL 或 Markdown 等交付物。', businessUses: ['下载分析报告', '将知识结果交给其他系统'] },
}

const STATE_NAMES: Record<string, string> = {
  message: '业务消息', artifact_payload: '文件内容', file_profile: '文件信息', extracted_content: '提取文本',
  patient_profile: '患者风险画像', profile_validation: '画像校验结果', risk_assessment: '风险评估', consultation: '会诊建议', result: '最终结果',
  prompt: '生成指令', schema: '输出结构定义', structured_output: '结构化生成结果', candidate: '候选结果', assertions: '业务规则断言', evaluation: '评测结果',
  paper_source: '论文来源', paper_config: '论文分析配置', paper_identity: '论文身份信息', raw_content_units: '原始内容单元', paper_sections: '论文章节', paper_chunks: '论文片段',
  chunk_understandings: '片段理解结果', section_analyses: '章节分析', chunk_relations: '片段关系', extraction_units: '证据提取项', evidence_links: '证据链接',
  knowledge_statements: '知识陈述', lineage_dag: '知识溯源图', structured_paper_analysis: '结构化论文分析', paper_export: '论文分析导出物',
}

export function capabilityPresentation(capabilityId: string): CapabilityPresentation {
  return PRESENTATIONS[capabilityId] ?? { name: capabilityId, summary: '该能力尚未配置中文业务说明。', businessUses: [] }
}

export function capabilityBusinessName(capabilityId: string): string {
  return capabilityPresentation(capabilityId).name
}

export function stateFieldName(field: string): string {
  return STATE_NAMES[field] ?? field
}

export function capabilityPresentationFor(capability: CapabilityManifest): CapabilityPresentation {
  const presentation = capabilityPresentation(capability.id)
  return presentation.name === capability.id
    ? { ...presentation, name: capability.display_name || capability.id, summary: capability.description || presentation.summary, businessUses: capability.business_examples ?? [] }
    : presentation
}
