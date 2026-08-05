import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import TestDrawer from '../src/components/sandbox/TestDrawer.vue'
import type { WorkflowDraftV2, WorkflowSandboxRunV2 } from '../src/types'

const draft = {
  id: 'draft-1', session_id: 'session-1', capability_refs: [], requirement_bindings: {}, explanations: [], risk_decisions: [], pending_decision: null, validation_errors: [],
  graph: {
    schema_version: 'workflow.graph.v2', id: 'g', revision: 1, name: '真实沙箱图', metadata: {},
    entrypoints: [{ id: 'main', start_node: 'download', input_schema: {}, output_schema: {} }],
    nodes: [{ id: 'download', kind: 'capability', ref: { id: 'paper.download', version: '1.0.0', content_sha256: null }, bindings: {}, input_schema: {}, output_schema: {}, config: {}, metadata: {} }],
    edges: [],
  },
} satisfies WorkflowDraftV2

const run = {
  id: 'sandbox-1', draft_id: 'draft-1', workspace_id: 'workspace-1', mode: 'contract_mock', status: 'SUCCEEDED', input: {}, output: { artifact: 'paper.pdf' }, validation_errors: [], started_at: '2026-07-30T00:00:00Z', finished_at: '2026-07-30T00:00:02Z',
  node_runs: [{ node_id: 'download', capability_id: 'paper.download', status: 'SUCCEEDED', input_fields: ['url'], output_fields: ['artifact'], error: null }],
} satisfies WorkflowSandboxRunV2

describe('TestDrawer', () => {
  it('renders the real sandbox result and emits the requested JSON input', async () => {
    const wrapper = mount(TestDrawer, { props: { open: true, draft, run, busy: false, modelValue: '{"query":"MRONJ"}' } })

    expect(wrapper.text()).toContain('真实沙箱图')
    expect(wrapper.text()).toContain('paper.download')
    expect(wrapper.text()).toContain('运行成功')
    expect(wrapper.text()).toContain('artifact')

    await wrapper.get('[data-testid="run-sandbox"]').trigger('click')
    expect(wrapper.emitted('run')?.[0]).toEqual(['{"query":"MRONJ"}'])
  })

  it('shows runtime field guidance and can fill schema examples', async () => {
    const guidedDraft = structuredClone(draft)
    guidedDraft.graph.entrypoints[0].input_schema = {
      type: 'object',
      properties: {
        literature_question: {
          type: 'string',
          title: '论文问题',
          description: '需要依据论文证据回答的问题。',
          examples: ['本文的核心方法是什么？'],
        },
      },
      required: ['literature_question'],
    }
    const wrapper = mount(TestDrawer, {
      props: { open: true, draft: guidedDraft, run: null, busy: false, modelValue: '{}' },
    })

    expect(wrapper.text()).toContain('本次运行需要的入口信息')
    expect(wrapper.text()).toContain('论文问题')
    expect(wrapper.text()).toContain('需要依据论文证据回答的问题')
    await wrapper.get('.runtime-input-guide button').trigger('click')
    expect(wrapper.emitted('update:modelValue')?.at(-1)?.[0]).toContain('本文的核心方法是什么')
  })
})
