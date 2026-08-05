import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import ClarificationCard from '../src/components/conversation/ClarificationCard.vue'

describe('clarification card', () => {
  it('localizes a legacy persisted option without display metadata', () => {
    const wrapper = mount(ClarificationCard, {
      props: {
        busy: false,
        decision: {
          id: 'legacy-output', fact_key: 'output.fields', question: '请选择最终结果',
          suggested_answers: [['literature_evidence_context']],
          graph_impact: 1, uncertainty: 0.8, risk: 0.2, user_cost: 0.2,
        },
      },
    })

    expect(wrapper.text()).toContain('论文证据上下文')
    expect(wrapper.text()).toContain('字段：literature_evidence_context')
  })

  it('shows a localized option while emitting its stable technical value', async () => {
    const wrapper = mount(ClarificationCard, {
      props: {
        busy: false,
        decision: {
          id: 'clarify-output',
          fact_key: 'output.fields',
          question: '请选择最终结果',
          suggested_answers: [['structured_paper_analysis']],
          suggested_options: [{
            value: ['structured_paper_analysis'],
            label: '结构化论文分析报告',
            description: '包含研究方法、主要结果和证据。',
            technical_value: 'structured_paper_analysis',
          }],
          graph_impact: 1,
          uncertainty: 0.8,
          risk: 0.2,
          user_cost: 0.2,
        },
      },
    })

    expect(wrapper.text()).toContain('结构化论文分析报告')
    expect(wrapper.text()).toContain('包含研究方法、主要结果和证据。')
    await wrapper.get('.clarification-options button').trigger('click')
    expect(wrapper.emitted('answer')?.[0]).toEqual([['structured_paper_analysis']])
  })

  it('shows actionable guidance and an example for manual input', () => {
    const wrapper = mount(ClarificationCard, {
      props: {
        busy: false,
        decision: {
          id: 'clarify-question',
          fact_key: 'input.literature_question',
          question: '请提供论文问题',
          description: '填写希望系统依据论文原文回答的具体研究问题。',
          input_placeholder: '例如：本文的核心方法是什么？',
          example: '本文的核心方法、实验结论和主要局限是什么？',
          suggested_answers: [],
          graph_impact: 1, uncertainty: 0.8, risk: 0.2, user_cost: 0.2,
        },
      },
    })

    expect(wrapper.text()).toContain('填写希望系统依据论文原文回答的具体研究问题')
    expect(wrapper.text()).toContain('本文的核心方法、实验结论和主要局限是什么')
    expect(wrapper.get('input').attributes('placeholder')).toBe('例如：本文的核心方法是什么？')
  })
})
