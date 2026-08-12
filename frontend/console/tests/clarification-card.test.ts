import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import ClarificationCard from '../src/components/conversation/ClarificationCard.vue'

const bundle = {
  id: 'bundle-1', requirement_revision: 2, content_sha256: 'a'.repeat(64), assumed: [{ fact_key: 'output.format', value: 'structured_paper_analysis_report', source: 'template', reason: '安全默认值' }],
  questions: [{ id: 'analysis-focus', fact_key: 'analysis.focus', label: '论文分析重点', description: '选择重点', parameter_kind: 'design_config' as const, control: 'multi_select' as const, default_value: null, allow_custom: true, min_selections: 1, max_selections: 4, validation_schema: {}, depends_on: [], options: [
    { id: 'method', value: 'method', label: '方法与实验设计', description: '方法', recommended: true, source: 'template' },
    { id: 'conclusion', value: 'conclusion', label: '结论与证据', description: '结论', recommended: true, source: 'template' },
  ] }],
}

describe('clarification card', () => {
  it('selects recommended options in a batch and keeps assumptions collapsed', async () => {
    const wrapper = mount(ClarificationCard, { props: { busy: false, bundle } })
    expect(wrapper.text()).toContain('系统已采用')
    await wrapper.get('.recommend-all').trigger('click')
    await wrapper.get('.primary-button').trigger('click')
    expect(wrapper.emitted('submit')?.[0]).toEqual([[{ question_id: 'analysis-focus', value: ['method', 'conclusion'] }]])
  })

  it('only renders custom input after Other is selected', async () => {
    const wrapper = mount(ClarificationCard, { props: { busy: false, bundle } })
    expect(wrapper.find('.custom-inline').exists()).toBe(false)
    await wrapper.get('.other-button').trigger('click')
    expect(wrapper.find('.custom-inline').exists()).toBe(true)
  })
})
