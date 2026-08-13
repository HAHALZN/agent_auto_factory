import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import buildFixture from '../../../tests/fixtures/top_down_v5/p3/multi-action-human-build-candidate.v5.json'
import BuildReviewPanel from '../src/components/v5/BuildReviewPanel.vue'
import type { WorkflowBuildCandidate, WorkflowBuildReview } from '../src/v5/contracts'

const candidate = buildFixture as unknown as WorkflowBuildCandidate
const review = {
  candidate_ref: { id: candidate.id, version: candidate.version, content_sha256: candidate.content_hash },
  workflow_revision_ref: candidate.workflow_revision_ref,
  actions: candidate.actions,
  human_gate_ids: candidate.human_gate_ids,
  execution_coverage: 'HUMAN_ONLY',
  blocking_errors: [],
} as WorkflowBuildReview

describe('V5 Build Review', () => {
  it('allows every Human-covered Action and displays no Catalog picker', () => {
    const wrapper = mount(BuildReviewPanel, { props: { review, candidateStatus: 'VALIDATED' } })
    expect(wrapper.findAll('[data-coverage="HUMAN_COVERED"]')).toHaveLength(4)
    expect(wrapper.findAll('[data-execution-mode="HUMAN_ONLY"]')).toHaveLength(3)
    expect(wrapper.text()).toContain('HUMAN_PRIMARY')
    expect(wrapper.text()).not.toContain('选择 Provider')
    expect(wrapper.get('[data-confirm-build]').attributes('disabled')).toBeUndefined()
  })

  it('always blocks a POLICY_BLOCKED Action', () => {
    const blocked = {
      ...review,
      actions: [{ ...review.actions[0], coverage: 'POLICY_BLOCKED' }],
      execution_coverage: 'BLOCKED',
    } as unknown as WorkflowBuildReview
    const wrapper = mount(BuildReviewPanel, { props: { review: blocked, candidateStatus: 'VALIDATED' } })
    expect(wrapper.get('[data-confirm-build]').attributes('disabled')).toBeDefined()
  })
})
