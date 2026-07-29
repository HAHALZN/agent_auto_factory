import { describe, expect, it } from 'vitest'

import { capabilityDetailNavigation } from '../src/capability-detail-navigation'
import type { BusinessBlockDetail } from '../src/types'

const businessBlock: BusinessBlockDetail = {
  id: 'document_preparation',
  title: '文档准备',
  goal: '准备文档',
  description: '绑定、检查并解析文档。',
  nodeIds: ['artifact_bind', 'document_extract'],
  executionMode: 'static',
}

describe('capability detail navigation', () => {
  it('returns to the business block when a member was opened from block details', () => {
    expect(capabilityDetailNavigation(businessBlock)).toEqual({
      actionLabel: '返回',
      actionAriaLabel: '返回流程块说明',
      returnBlock: businessBlock,
    })
  })

  it('closes when a capability was opened directly from the expanded canvas', () => {
    expect(capabilityDetailNavigation(null)).toEqual({
      actionLabel: '关闭',
      actionAriaLabel: '关闭能力说明',
      returnBlock: null,
    })
  })
})
