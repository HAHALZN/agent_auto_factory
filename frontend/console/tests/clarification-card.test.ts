import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import ClarificationCard from '../src/components/conversation/ClarificationCard.vue'
import type { DecisionBundleV4 } from '../src/types'

const bundle: DecisionBundleV4 = {
  id: 'bundle-1',
  requirement_revision: 3,
  content_sha256: 'a'.repeat(64),
  assumed: [{ fact_key: 'output.format', value: 'report', source: 'template', reason: '论文分析默认使用报告。' }],
  questions: [{
    id: 'analysis-focus',
    fact_key: 'analysis.focus',
    label: '论文分析重点',
    description: '选择希望优先覆盖的内容。',
    parameter_kind: 'design_config',
    control: 'multi_select',
    options: [
      { id: 'method', value: 'method', label: '方法', description: '研究方法', recommended: true, source: 'template' },
      { id: 'conclusion', value: 'conclusion', label: '结论', description: '核心结论', recommended: true, source: 'template' },
      { id: 'limitations', value: 'limitations', label: '局限', description: '研究局限', recommended: false, source: 'template' },
    ],
    default_value: null,
    allow_custom: true,
    min_selections: 1,
    max_selections: 2,
    validation_schema: { type: 'array' },
    depends_on: [],
  }],
}

describe('clarification card', () => {
  it('preselects recommended values and submits one bundle atomically', async () => {
    const wrapper = mount(ClarificationCard, { props: { busy: false, bundle } })

    expect(wrapper.text()).toContain('系统已采用（1）')
    expect(wrapper.findAll('.clarification-options button').filter((item) => item.classes('selected'))).toHaveLength(2)
    await wrapper.get('.primary-button').trigger('click')
    expect(wrapper.emitted('submit')?.[0]).toEqual([[
      { question_id: 'analysis-focus', value: ['method', 'conclusion'] },
    ]])
  })

  it('keeps custom input hidden until Other is selected', async () => {
    const wrapper = mount(ClarificationCard, { props: { busy: false, bundle } })

    expect(wrapper.find('.custom-inline').exists()).toBe(false)
    await wrapper.get('.other-button').trigger('click')
    expect(wrapper.find('.custom-inline').exists()).toBe(true)
  })

  it('enforces the maximum number of selected options in the client', async () => {
    const wrapper = mount(ClarificationCard, { props: { busy: false, bundle } })

    await wrapper.findAll('.clarification-options button')[2].trigger('click')
    expect(wrapper.findAll('.clarification-options button').filter((item) => item.classes('selected'))).toHaveLength(2)
  })
})
