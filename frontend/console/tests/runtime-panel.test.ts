import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import RuntimePanel from '../src/components/runtime/RuntimePanel.vue'
import type { WorkflowReleaseV2, WorkflowRunV2 } from '../src/types'

const release = { id: 'release-1', draft_id: 'draft-1', session_id: 'session-1', workspace_id: 'workspace-1', graph_id: 'graph-1', version: '1.2.0', status: 'PUBLISHED', graph_sha256: 'g', package_sha256: 'p', object_key: 'delivery/package', capability_lock: [], package_lock: [], published_at: '' } satisfies WorkflowReleaseV2
const run = { id: 'run-1', release_id: 'release-1', workspace_id: 'workspace-1', graph_id: 'graph-1', graph_version: '1.2.0', entrypoint_id: 'main', status: 'WAITING_USER', input: {}, output: null, error: null, waiting_node_id: 'approve', trace_id: 'trace-1', events: [], created_at: '', updated_at: '' } satisfies WorkflowRunV2

describe('RuntimePanel', () => {
  it('shows a real release and human-waiting run', async () => {
    const wrapper = mount(RuntimePanel, {
      props: {
        open: true,
        release,
        run,
        busy: false,
        input: '{}',
        inputSchema: { type: 'object', properties: { priority: { type: 'string', enum: ['normal', 'urgent'] } } },
        decision: '{"approved":true}',
      },
    })
    expect(wrapper.text()).toContain('1.2.0')
    expect(wrapper.find('[data-testid="schema-parameter-form"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('等待人工确认')
    expect(wrapper.text()).toContain('approve')
    await wrapper.get('[data-testid="resume-run"]').trigger('click')
    expect(wrapper.emitted('resume')?.[0]).toEqual(['{"approved":true}'])
  })
})
