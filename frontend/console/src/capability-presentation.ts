import type { CapabilityManifest } from './types'

export type CapabilityPresentation = {
  name: string
  summary: string
  businessUses: string[]
}

export type CapabilityDisplayLocale = 'en' | 'zh-CN'

const PRESENTATIONS: Record<string, CapabilityPresentation> = {
  'llm.structured-generate': { name: '按结构生成内容', summary: '在既定 Schema 约束下生成结构化内容，而不是自由文本。', businessUses: ['生成格式固定的摘要或表单', '将自然语言转换为结构化字段'] },
  'evaluation.schema-validity': { name: '校验结果结构', summary: '验证候选结果是否满足约定的数据结构和必填字段。', businessUses: ['发现输出格式问题', '保证下游接口可稳定消费'] },
  'evaluation.rule-assertion': { name: '校验业务规则', summary: '依据明确断言检查结果是否符合关键业务规则。', businessUses: ['验证高风险场景处理是否正确', '执行回归与安全规则检查'] },
  'control.dynamic-agent': { name: '受控动态决策', summary: '在预先锁定的能力白名单内，根据当前结果选择下一步操作。', businessUses: ['处理需要动态判断的复杂流程', '在不改变主流程的前提下灵活选择后续步骤'] },
  'paper.normalize': { name: '规范化论文内容', summary: '将通用文档解析结果转换为论文身份和可追溯内容单元。', businessUses: ['整理已解析论文', '建立可追溯的原始内容'] },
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
  message: '业务消息', artifact_payload: '文件内容', file_profile: '文件信息', document_content: '文档内容',
  patient_profile: '患者风险画像', profile_validation: '画像校验结果', risk_assessment: '风险评估', consultation: '会诊建议', result: '最终结果',
  prompt: '生成指令', schema: '输出结构定义', structured_output: '结构化生成结果', candidate: '候选结果', assertions: '业务规则断言', evaluation: '评测结果',
  paper_source: '论文来源', paper_config: '论文分析配置', paper_identity: '论文身份信息', raw_content_units: '原始内容单元', paper_sections: '论文章节', paper_chunks: '论文片段',
  chunk_understandings: '片段理解结果', section_analyses: '章节分析', chunk_relations: '片段关系', extraction_units: '证据提取项', evidence_links: '证据链接',
  knowledge_statements: '知识陈述', lineage_dag: '知识溯源图', structured_paper_analysis: '结构化论文分析', paper_export: '论文分析导出物',
}

export function capabilityPresentation(
  capabilityId: string,
  locale: CapabilityDisplayLocale = 'en',
): CapabilityPresentation {
  if (locale === 'zh-CN') {
    return PRESENTATIONS[capabilityId] ?? {
      name: capabilityId,
      summary: '该能力尚未配置中文业务说明。',
      businessUses: [],
    }
  }
  return {
    name: capabilityId,
    summary: 'No English capability description is available.',
    businessUses: [],
  }
}

export function capabilityBusinessName(
  capability: string | CapabilityManifest,
  locale: CapabilityDisplayLocale = 'en',
): string {
  return typeof capability === 'string'
    ? capabilityPresentation(capability, locale).name
    : capabilityPresentationFor(capability, locale).name
}

export function stateFieldName(field: string): string {
  return STATE_NAMES[field] ?? field
}

export function capabilityPresentationFor(
  capability: CapabilityManifest,
  locale: CapabilityDisplayLocale = 'en',
): CapabilityPresentation {
  const localized = locale === 'zh-CN' ? capability.i18n?.['zh-CN'] : undefined
  if (localized) {
    return {
      name: localized.display_name,
      summary: localized.description,
      businessUses: localized.business_examples,
    }
  }
  if (locale === 'en') {
    return {
      name: capability.display_name || capability.id,
      summary: capability.description || 'No English capability description is available.',
      businessUses: capability.business_examples ?? [],
    }
  }
  const presentation = capabilityPresentation(capability.id, locale)
  return presentation.name === capability.id
    ? {
        ...presentation,
        name: capability.display_name || capability.id,
        summary: capability.description || presentation.summary,
        businessUses: capability.business_examples ?? [],
      }
    : presentation
}
