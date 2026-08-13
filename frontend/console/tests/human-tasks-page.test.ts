import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { HumanTaskV5 } from '../src/v5/contracts'

const actionTask = {
  schema_version: 'human-task.v5',
  id: '11111111-1111-4111-8111-111111111111',
  workspace_id: '22222222-2222-4222-8222-222222222222',
  run_id: '33333333-3333-4333-8333-333333333333',
  action_execution_id: '44444444-4444-4444-8444-444444444444',
  stage_id: 'contract_match',
  action_id: 'match_invoice',
  gate_id: null,
  kind: 'ACTION_WORK',
  template_ref: { id: 'invoice-review', version: 1, content_sha256: 'a'.repeat(64) },
  request: {
    instructions: '为发票匹配合同',
    input: { invoice_id: 'INV-1' },
    action_contract_ref: { id: 'match_invoice', version: 1, content_sha256: 'c'.repeat(64) },
    standard_output_schema: { type: 'object', required: ['contract_id', 'accepted'] },
    sla_seconds: 3600,
    eligible_roles: ['workflow_operator'],
    assignment_policy: 'SHARED_TASK_POOL',
    acceptance: [{ id: 'schema', description: '提交合同匹配证据', validator_ref: { id: 'validator.json-schema' } }],
  },
  status: 'AVAILABLE',
  version: 1,
  assigned_to: null,
  claimed_by: null,
  submission: null,
  validation_errors: [],
  deadline_at: null,
  created_at: '2026-08-10T00:00:00Z',
  updated_at: '2026-08-10T00:00:00Z',
} as HumanTaskV5

const gateTask = {
  ...actionTask,
  id: '55555555-5555-4555-8555-555555555555',
  action_execution_id: null,
  action_id: null,
  gate_id: 'approve_match',
  kind: 'GATE_DECISION',
  template_ref: null,
  request: { title: '确认匹配结果', instructions: '选择业务分支', routes: ['approve', 'reject'] },
} as HumanTaskV5

vi.mock('../src/api', () => ({
  newIdempotencyKey: () => 'submission-1',
  api: vi.fn((path: string) => Promise.resolve(path.includes('scope=mine') ? [] : [actionTask, gateTask])),
  post: vi.fn((path: string, body: Record<string, unknown>) => {
    const task = path.includes(gateTask.id) ? gateTask : actionTask
    if (path.endsWith('/claim')) return Promise.resolve({ ...task, status: 'CLAIMED', version: 2, claimed_by: 'user-1' })
    return Promise.resolve({
      human_task_id: task.id,
      submission_id: String(body.submission_id),
      request_sha256: 'b'.repeat(64),
      replayed: false,
      created_at: '2026-08-10T00:01:00Z',
      task: { ...task, status: 'COMPLETED', version: Number(body.expected_version) + 1, submission: body },
    })
  }),
}))

import HumanTasksPage from '../src/pages/HumanTasksPage.vue'
import { useHumanTasksStore } from '../src/stores/human-tasks'

describe('V5 Human Task Center', () => {
  beforeEach(() => vi.clearAllMocks())

  it('keeps Action Work and HUMAN_GATE distinct and claims without assigning a person', async () => {
    const wrapper = mount(HumanTasksPage, { global: { plugins: [createPinia()] } })
    await flushPromises()

    expect(wrapper.attributes('data-contract-version')).toBe('v5')
    expect(wrapper.findAll('[data-task-kind="ACTION_WORK"]')).toHaveLength(1)
    expect(wrapper.findAll('[data-task-kind="GATE_DECISION"]')).toHaveLength(1)
    await wrapper.get(`[data-task-kind="ACTION_WORK"]`).trigger('click')
    expect(wrapper.text()).toContain('INV-1')
    await wrapper.get('.v5-task button').trigger('click')
    await flushPromises()

    const apiModule = await import('../src/api')
    expect(apiModule.post).toHaveBeenCalledWith(
      `/control/api/v5/human-tasks/${actionTask.id}/claim`,
      { expected_version: 1, idempotency_key: 'submission-1' },
      { 'Idempotency-Key': 'submission-1' },
    )
  })

  it('shows structured validator errors and submits corrected standard output', async () => {
    const pinia = createPinia()
    const wrapper = mount(HumanTasksPage, { global: { plugins: [pinia] } })
    await flushPromises()
    const store = useHumanTasksStore(pinia)
    store.selected = {
      ...actionTask,
      status: 'NEEDS_REVISION',
      version: 3,
      claimed_by: '66666666-6666-4666-8666-666666666666',
      validation_errors: [{ path: 'accepted', message: 'is required' }],
      request: {
        ...actionTask.request,
        revision_history: [{
          round: 1,
          submission_id: 'first-attempt',
          submitted_at: '2026-08-10T00:01:00Z',
          validation_errors: [{ path: 'accepted', message: 'is required' }],
        }],
      },
    }
    await flushPromises()

    expect(wrapper.text()).toContain('is required')
    expect(wrapper.text()).toContain('返工历史')
    expect(wrapper.text()).toContain('提交合同匹配证据')
    await wrapper.get('textarea[aria-label="Action standard output JSON"]').setValue('{"contract_id":"C-1","accepted":true}')
    await wrapper.get('.v5-task button').trigger('click')
    await flushPromises()

    const apiModule = await import('../src/api')
    expect(apiModule.post).toHaveBeenCalledWith(
      `/control/api/v5/human-tasks/${actionTask.id}/submissions`,
      {
        submission_id: 'submission-1',
        expected_version: 3,
        output: { contract_id: 'C-1', accepted: true },
        attachment_ids: [],
      },
      { 'Idempotency-Key': 'submission-1' },
    )
  })

  it('submits a gate route as a decision, never as Action output', async () => {
    const pinia = createPinia()
    const wrapper = mount(HumanTasksPage, { global: { plugins: [pinia] } })
    await flushPromises()
    const store = useHumanTasksStore(pinia)
    store.selected = { ...gateTask, status: 'CLAIMED', version: 2, claimed_by: '66666666-6666-4666-8666-666666666666' }
    await flushPromises()

    await wrapper.get('input[value="approve"]').setValue(true)
    await wrapper.get('.v5-gate button').trigger('click')
    await flushPromises()

    const apiModule = await import('../src/api')
    expect(apiModule.post).toHaveBeenCalledWith(
      `/control/api/v5/human-tasks/${gateTask.id}/submissions`,
      {
        submission_id: 'submission-1',
        expected_version: 2,
        decision_id: 'submission-1',
        selected_route: 'approve',
        attachment_ids: [],
      },
      { 'Idempotency-Key': 'submission-1' },
    )
  })
})
