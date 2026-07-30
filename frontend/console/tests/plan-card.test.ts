import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import PlanReviewCard from '../src/components/conversation/PlanReviewCard.vue'
import type { AgentPlanReviewV2 } from '../src/types'

const review: AgentPlanReviewV2 = {
  revision: 2,
  title: '论文下载 Agent 计划',
  objective: '下载开放论文',
  summary: '确认后生成流程。',
  items: [{
    id: 'download', order: 1, title: '下载开放论文', description: '获取 PDF', status: 'ready',
    required_inputs: ['oa_candidate'], expected_outputs: ['artifact_ref'],
    input_fields: [{ key: 'oa_candidate', label: '选定的开放全文', description: '准备下载的全文' }],
    output_fields: [{ key: 'artifact_ref', label: '文件引用', description: '下载后的文件引用' }],
    selected_capability: { id: 'literature.oa-download', version: '1.0.0', display_name: '下载开放论文', reason: '目标匹配' },
    alternative_capabilities: [], depends_on: [], risk_level: 'low', blocking_reason: null,
  }],
  included_scope: ['论文下载'], excluded_scope: [], assumptions: [], risks: [],
  pending_decision: null, confirmable: true, validation_summary: ['能力契约可连接'],
}

describe('conversation plan card', () => {
  it('does not expose confirmation for a non-confirmable plan', () => {
    const wrapper = mount(PlanReviewCard, {
      props: { review: { ...review, confirmable: false }, status: 'DRAFT', busy: false },
    })
    expect(wrapper.find('[data-testid="confirm-plan"]').exists()).toBe(false)
  })

  it('emits confirmation for a ready plan', async () => {
    const wrapper = mount(PlanReviewCard, {
      props: { review, status: 'READY', busy: false },
    })
    await wrapper.get('[data-testid="confirm-plan"]').trigger('click')
    expect(wrapper.emitted('confirm')).toHaveLength(1)
  })

  it('shows localized input and output labels instead of technical keys', () => {
    const wrapper = mount(PlanReviewCard, {
      props: { review, status: 'READY', busy: false },
    })
    expect(wrapper.text()).toContain('输入：选定的开放全文 · 输出：文件引用')
    expect(wrapper.text()).not.toContain('输入：oa_candidate')
  })
})
