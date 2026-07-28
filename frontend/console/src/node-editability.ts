import type {
  CapabilityManifest,
  ManifestNode,
  SolutionManifest,
} from './types'

const FIXED_BOUNDARY_CAPABILITIES = new Set([
  'paper.normalize',
  'paper.structure-parse',
  'paper.export',
])

const CONFIG_FIELD_NAMES: Record<string, string> = {
  analysis_goal: '分析目标',
  output_language: '输出语言',
  analysis_depth: '分析深度',
  enable_block_llm: '片段模型分析',
  enable_section_llm: '章节模型分析',
  enable_relation_llm: '关系模型分析',
  enable_knowledge_llm: '知识模型分析',
  confidence_threshold: '置信度阈值',
  max_evidence_links: '最大证据数量',
  goal: 'Agent 职责',
  allowed_capabilities: '能力白名单',
  max_steps: '最大步骤',
  max_total_seconds: '最长运行时间',
  max_model_tokens: '模型 Token 预算',
}

export function configurationFieldName(field: string): string {
  return CONFIG_FIELD_NAMES[field] ?? field
}

export interface NodeEditability {
  canConfigure: boolean
  canEditStructure: boolean
  canDeleteDirectly: boolean
  configurableFields: string[]
  constraints: string[]
}

export function nodeEditability(
  node: ManifestNode,
  manifest: SolutionManifest,
  capabilities: CapabilityManifest[],
): NodeEditability {
  const capability = capabilities.find(
    (item) =>
      item.id === node.capability.id && item.version === node.capability.version,
  )
  const configurableFields =
    node.capability.id === 'control.dynamic-agent'
      ? [
          'goal',
          'allowed_capabilities',
          'max_steps',
          'max_total_seconds',
          'max_model_tokens',
        ]
      : (capability?.customer_overridable_fields ?? []).map((item) =>
          item.replace(/^\//, ''),
        )
  const isStart = manifest.entrypoints.some((entrypoint) =>
    (entrypoint.start_nodes ?? []).includes(node.id),
  )
  const outgoing = manifest.edges.filter((edge) => edge.source === node.id)
  const isTerminal = outgoing.length === 0
  const provides = new Set(capability?.provides ?? [])
  const dependencyLocked = outgoing.some((edge) => {
    const target = manifest.nodes.find((item) => item.id === edge.target)
    const targetCapability = capabilities.find(
      (item) =>
        item.id === target?.capability.id &&
        item.version === target?.capability.version,
    )
    return (targetCapability?.requires ?? []).some((field) => provides.has(field))
  })
  const isFixedBoundary =
    FIXED_BOUNDARY_CAPABILITIES.has(node.capability.id) ||
    capability?.kind === 'evaluator'
  const canEditStructure = !isFixedBoundary
  const canDeleteDirectly =
    canEditStructure && !isStart && !isTerminal && !dependencyLocked
  const constraints: string[] = []
  if (isStart) constraints.push('流程入口不可直接删除')
  if (isTerminal) constraints.push('结果出口不可直接删除')
  if (dependencyLocked) constraints.push('下游依赖该节点产出，需要同时重排流程')
  if (isFixedBoundary) constraints.push('平台边界节点只允许开放配置，不允许直接改结构')
  if (!configurableFields.length) constraints.push('该能力没有向业务人员开放配置字段')
  return {
    canConfigure: configurableFields.length > 0,
    canEditStructure,
    canDeleteDirectly,
    configurableFields,
    constraints,
  }
}
