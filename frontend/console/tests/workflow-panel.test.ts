import { mount, shallowMount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import NodeInspector from '../src/components/workflow/NodeInspector.vue'
import WorkflowPanel from '../src/components/workflow/WorkflowPanel.vue'
import type { WorkflowDraftV2, WorkflowNodeV2 } from '../src/types'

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

describe('WorkflowPanel delivery controls', () => {
  it('allows an explicit release version and contains invalid graph errors', async () => {
    const draft: WorkflowDraftV2 = {
      id: 'draft', session_id: 'session', capability_refs: [], requirement_bindings: {}, explanations: [], risk_decisions: [], pending_decision: null, validation_errors: [],
      graph: {
        schema_version: 'workflow.graph.v2', id: 'graph', revision: 1, name: '发布图', metadata: {}, entrypoints: [],
        nodes: [{ id: 'start', kind: 'start', ref: null, bindings: {}, input_schema: {}, output_schema: {}, config: {}, metadata: {} }],
        edges: [{ id: 'bad', source: 'start', target: 'missing', control: { type: 'success', route: null, default: false, expression: null }, data_mapping: [] }],
      },
    }
    const wrapper = shallowMount(WorkflowPanel, { props: { draft, canRelease: true, version: '1.0.0' } })

    expect(wrapper.text()).toContain('无法展示 Graph IR')
    await wrapper.get('[data-testid="release-version"]').setValue('1.3.0')
    expect(wrapper.emitted('update:version')?.[0]).toEqual(['1.3.0'])
  })
})
