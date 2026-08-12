import { createPinia, setActivePinia } from 'pinia'
import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'

import ChatWorkspace from '../src/components/conversation/ChatWorkspace.vue'
import { useAgentCreationStore } from '../src/stores/agent-creation'
import type { AgentSessionViewV2 } from '../src/types'

const clarificationSession: AgentSessionViewV2 = {
  id: 'session-1', workspace_id: 'workspace-1', phase: 'CLARIFICATION', messages: [],
  requirement_context: { session_id: 'session-1', revision: 1, facts: [] }, understanding: {},
  solution: null,
  pending_decision: null,
  decision_bundle: {
    id: 'bundle-1', requirement_revision: 1, content_sha256: 'a'.repeat(64), assumed: [], questions: [{
      id: 'analysis-focus', fact_key: 'analysis.focus', label: '论文分析重点', description: '',
      parameter_kind: 'design_config', control: 'single_select',
      options: [{ id: 'report', value: 'report', label: '最终报告', description: '', recommended: true, source: 'template' }],
      default_value: null, allow_custom: false, min_selections: 1, max_selections: 1,
      validation_schema: {}, depends_on: [],
    }],
  },
  draft: null, sandbox_run: null, release: null, events: [],
}

describe('real conversation workspace', () => {
  beforeEach(() => setActivePinia(createPinia()))

  it('renders a pending decision inside the chat flow', () => {
    useAgentCreationStore().session = clarificationSession
    const wrapper = mount(ChatWorkspace, {
      props: { mode: 'builder', featureOpen: false, projectName: '新建 Agent' },
    })
    expect(wrapper.get('[data-testid="clarification-card"]').text()).toContain('论文分析重点')
    expect(wrapper.get('[aria-label="展开设计面板"]').attributes('disabled')).toBeUndefined()
    expect(wrapper.text()).toContain('需求分析中')
  })

  it('renders the prototype welcome state before a session exists', () => {
    const wrapper = mount(ChatWorkspace, {
      props: { mode: 'welcome', featureOpen: false, projectName: '新建 Agent' },
    })
    expect(wrapper.text()).toContain('今天想创建什么？')
  })

  it('shows a routed turn failure instead of silently restoring the composer', () => {
    const creation = useAgentCreationStore()
    creation.session = clarificationSession
    creation.error = '当前会话状态不允许执行该操作'
    const wrapper = mount(ChatWorkspace, {
      props: { mode: 'builder', featureOpen: false, projectName: '新建 Agent' },
    })

    expect(wrapper.get('[role="alert"]').text()).toContain('当前会话状态不允许')
  })
})
