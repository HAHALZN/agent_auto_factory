import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it } from 'vitest'

import AgentCreationPage from '../src/pages/AgentCreationPage.vue'
import { useAgentCreationStore } from '../src/stores/agent-creation'
import type { AgentSessionViewV2, WorkflowDraftV2 } from '../src/types'

const draft: WorkflowDraftV2 = {
  id: 'draft-1',
  session_id: 'session-1',
  capability_refs: [],
  requirement_bindings: {},
  explanations: [],
  risk_decisions: [],
  pending_decision: null,
  validation_errors: [],
  graph: {
    schema_version: 'workflow.graph.v2',
    id: 'graph-1',
    revision: 1,
    name: '论文下载流程',
    entrypoints: [],
    nodes: [],
    edges: [],
    metadata: {},
  },
}

function session(status: 'READY' | 'CONFIRMED', workflowDraft: WorkflowDraftV2 | null): AgentSessionViewV2 {
  return {
    id: 'session-1',
    workspace_id: 'workspace-1',
    phase: status === 'CONFIRMED' ? 'BUILDING' : 'SOLUTION_REVIEW',
    messages: [],
    requirement_context: {
      session_id: 'session-1',
      revision: 2,
      facts: [],
    },
    understanding: {},
    solution: {
      id: 'solution-1',
      name: '论文下载 Agent',
      goal: '检索并下载符合条件的开放论文。',
      target_users: ['科研人员'],
      business_steps: ['文献检索', '开放获取校验', '论文下载'],
      assumptions: [],
      risks: [],
      pending_decision: null,
      status,
      requirement_revision: 2,
      plan_review: {
        revision: 2,
        title: '论文下载计划',
        objective: '检索并下载开放论文',
        summary: '确认后生成正式流程。',
        items: [
          {
            id: 'search',
            order: 1,
            title: '文献检索',
            description: '根据主题检索候选论文。',
            status: 'ready',
            required_inputs: ['query'],
            expected_outputs: ['papers'],
            selected_capability: {
              id: 'literature.search',
              version: '1.0.0',
              display_name: '文献检索',
              reason: '目标匹配',
            },
            alternative_capabilities: [],
            depends_on: [],
            risk_level: 'low',
            blocking_reason: null,
          },
          {
            id: 'download',
            order: 2,
            title: '论文下载',
            description: '下载确认可合法获取的论文。',
            status: 'ready',
            required_inputs: ['papers'],
            expected_outputs: ['paper_file'],
            selected_capability: null,
            alternative_capabilities: [],
            depends_on: ['search'],
            risk_level: 'low',
            blocking_reason: null,
          },
        ],
        included_scope: ['文献检索', '论文下载'],
        excluded_scope: ['论文分析'],
        assumptions: [],
        risks: [],
        pending_decision: null,
        confirmable: true,
        validation_summary: ['能力契约可连接'],
      },
    },
    pending_decision: null,
    draft: workflowDraft,
    sandbox_run: null,
    release: null,
    events: [],
  }
}

describe('Agent creation progressive design surface', () => {
  beforeEach(() => setActivePinia(createPinia()))

  it('keeps the planning welcome state visible before a session exists', () => {
    const wrapper = mount(AgentCreationPage)

    expect(wrapper.classes()).toContain('is-split')
    expect(wrapper.get('[data-testid="agent-design-panel"]').text()).toContain('正在形成业务流程')
  })

  it('shows a read-only parent-flow preview before the plan is confirmed', () => {
    useAgentCreationStore().session = session('READY', null)

    const wrapper = mount(AgentCreationPage, {
      slots: { workflow: '<div data-testid="workflow-slot">正式流程</div>' },
    })

    expect(wrapper.get('[data-testid="agent-design-panel"]').text()).toContain('计划待确认')
    expect(wrapper.get('[data-testid="plan-preview"]').text()).toContain('文献检索')
    expect(wrapper.find('[data-testid="workflow-slot"]').exists()).toBe(false)
  })

  it('switches to the formal workflow surface after confirmation', () => {
    useAgentCreationStore().session = session('CONFIRMED', draft)

    const wrapper = mount(AgentCreationPage, {
      slots: { workflow: '<div data-testid="workflow-slot">正式流程</div>' },
    })

    expect(wrapper.get('[data-testid="workflow-slot"]').text()).toContain('正式流程')
    expect(wrapper.find('[data-testid="agent-design-panel"]').exists()).toBe(false)
  })
})
