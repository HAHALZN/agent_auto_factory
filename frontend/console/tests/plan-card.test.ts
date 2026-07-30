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
})
