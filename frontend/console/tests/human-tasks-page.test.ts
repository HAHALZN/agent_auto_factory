import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const availableTask = {
  id: 'task-1', workspace_id: 'workspace-1', run_id: 'run-1', stage_id: 'contract_match', node_id: 'contract_match', delegation_sequence: 0,
  status: 'OPEN' as const, version: 1,
  request: {
    objective: '为发票匹配合同', instructions: '核对候选合同', input: { invoice_id: 'INV-1' }, partial_result: { contract_id: 'C-1', confidence: 0.4 },
    output_schema: { type: 'object', properties: { contract_id: { type: 'string' }, accepted: { type: 'boolean' } }, required: ['contract_id', 'accepted'] },
    acceptance_policy: {}, deadline_seconds: null, delegation_depth: 0, resume_context: {},
  },
  claimed_by: null, claimed_at: null, submitted_output: null, validation_errors: [], deadline_at: null,
  created_at: '2026-08-10T00:00:00Z', updated_at: '2026-08-10T00:00:00Z',
}

vi.mock('../src/api', () => ({
  newIdempotencyKey: () => 'submission-1',
  api: vi.fn((path: string) => Promise.resolve(path.includes('scope=mine') ? { tasks: [] } : { tasks: [availableTask] })),
  post: vi.fn(() => Promise.resolve({ ...availableTask, status: 'CLAIMED', version: 2, claimed_by: 'user-1' })),
}))

import HumanTasksPage from '../src/pages/HumanTasksPage.vue'
import { useHumanTasksStore } from '../src/stores/human-tasks'

describe('Human Task Center', () => {
  beforeEach(() => vi.clearAllMocks())

  it('lists unassigned tasks and claims one without selecting an assignee', async () => {
    const wrapper = mount(HumanTasksPage, { global: { plugins: [createPinia()] } })
    await flushPromises()

    expect(wrapper.text()).toContain('Agent 只派发结构化任务，不指定具体执行者')
    await wrapper.get('.task-card').trigger('click')
    expect(wrapper.text()).toContain('INV-1')
    await wrapper.get('.primary-button').trigger('click')
    await flushPromises()

    const apiModule = await import('../src/api')
    expect(apiModule.post).toHaveBeenCalledWith(
      '/control/api/v4/human-tasks/task-1/claim',
      { expected_version: 1 },
      { 'Idempotency-Key': 'submission-1' },
    )
  })

  it('shows validator errors and submits a corrected structured result', async () => {
    const pinia = createPinia()
    const wrapper = mount(HumanTasksPage, { global: { plugins: [pinia] } })
    await flushPromises()
    const store = useHumanTasksStore(pinia)
    store.selected = {
      ...availableTask,
      status: 'NEEDS_REVISION',
      version: 3,
      claimed_by: 'user-1',
      validation_errors: ['accepted: is required'],
    }
    await flushPromises()

    expect(wrapper.text()).toContain('accepted: is required')
    const inputs = wrapper.findAll('.result-form input')
    await inputs[0].setValue('C-1')
    await inputs[1].setValue(true)
    await wrapper.findAll('.primary-button').at(-1)!.trigger('click')
    await flushPromises()

    const apiModule = await import('../src/api')
    expect(apiModule.post).toHaveBeenCalledWith(
      '/control/api/v4/human-tasks/task-1/submissions',
      {
        submission_id: 'submission-1',
        output: { contract_id: 'C-1', accepted: true },
        attachment_ids: [],
      },
      { 'Idempotency-Key': 'submission-1' },
    )
  })
})
