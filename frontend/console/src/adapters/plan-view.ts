import type { AgentPlanReviewV2 } from '../types'
import { fieldLabel } from './field-display'

export interface PlanCardStepView {
  id: string
  order: number
  title: string
  description: string
  stateLabel: string
  capability: string | null
  inputs: string[]
  outputs: string[]
  blockingReason: string | null
}

export interface PlanCardView {
  title: string
  summary: string
  stateLabel: string
  confirmable: boolean
  steps: PlanCardStepView[]
  question: string | null
  validations: string[]
  risks: string[]
  excludedScope: string[]
}

const statusLabels = {
  ready: '可构建',
  needs_input: '需要输入',
  blocked: '暂时阻塞',
  excluded: '不包含',
} as const

export function toPlanCard(review: AgentPlanReviewV2): PlanCardView {
  return {
    title: review.title,
    summary: review.summary,
    stateLabel: review.confirmable ? '可以构建' : '需要补充',
    confirmable: review.confirmable,
    steps: review.items.map((item) => {
      const inputs = item.input_fields?.length
        ? item.input_fields.map((field) => field.label)
        : item.required_inputs.map(fieldLabel)
      const outputs = item.output_fields?.length
        ? item.output_fields.map((field) => field.label)
        : item.expected_outputs.map(fieldLabel)
      return {
        id: item.id,
        order: item.order,
        title: item.title,
        description: item.description,
        stateLabel: statusLabels[item.status],
        capability: item.selected_capability
          ? `${item.selected_capability.id}@${item.selected_capability.version}`
          : null,
        inputs,
        outputs,
        blockingReason: item.status === 'needs_input' && item.blocking_reason?.startsWith('缺少输入：')
          ? `缺少输入：${inputs.join('、')}`
          : item.blocking_reason,
      }
    }),
    question: review.pending_decision?.question ?? null,
    validations: review.validation_summary,
    risks: review.risks,
    excludedScope: review.excluded_scope,
  }
}
