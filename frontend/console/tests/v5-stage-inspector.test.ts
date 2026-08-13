import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import workflowFixture from '../../../tests/fixtures/top_down_v5/p2/multi-action-human-workflow.v5.json'
import StageInspector from '../src/components/v5/StageInspector.vue'
import type { WorkflowGraphV5 } from '../src/v5/contracts'

describe('V5 Stage Inspector', () => {
  it('opens ActionFlow inside a Stage and shows every Action Contract dimension', async () => {
    const graph = workflowFixture as unknown as WorkflowGraphV5
    const node = graph.nodes.find((item) => item.kind === 'STAGE')
    if (!node || node.kind !== 'STAGE') throw new Error('fixture has no Stage')
    const wrapper = mount(StageInspector, { props: { stage: node.stage } })

    await wrapper.get('[data-action-id="collect_sources"]').trigger('click')
    expect(wrapper.text()).toContain('标准输出')
    expect(wrapper.text()).toContain('验收规则')
    expect(wrapper.text()).toContain('失败语义')
    expect(wrapper.text()).toContain('数据分类')
    expect(wrapper.text()).not.toContain('选择 Provider')
  })
})
