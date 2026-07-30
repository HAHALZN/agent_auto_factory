import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import NodeInspector from '../src/components/workflow/NodeInspector.vue'
import type { WorkflowNodeV2 } from '../src/types'

const node: WorkflowNodeV2 = {
  id: 'search',
  kind: 'capability',
  ref: { id: 'literature.search', version: '2.0.0', content_sha256: null },
  bindings: { query: 'requirement.topic' },
  input_schema: { required: ['query'] },
  output_schema: { properties: { papers: { type: 'array' } } },
  config: {},
  metadata: { display_name: '文献检索' },
}

describe('NodeInspector', () => {
  it('shows real Graph IR node details and emits close', async () => {
    const wrapper = mount(NodeInspector, { props: { node } })

    expect(wrapper.text()).toContain('文献检索')
    expect(wrapper.text()).toContain('literature.search@2.0.0')
    expect(wrapper.text()).toContain('query')

    await wrapper.get('[aria-label="关闭节点详情"]').trigger('click')
    expect(wrapper.emitted('close')).toHaveLength(1)
  })
})
