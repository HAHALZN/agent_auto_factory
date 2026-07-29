import { describe, expect, it } from 'vitest'

import { designMessagesAfterHandoff } from '../src/conversation-handoff'

type DesignMessage = {
  id: string
  sequence: number
  role: 'user' | 'assistant'
  content: string
}

function designMessage(
  id: string,
  sequence: number,
  role: 'user' | 'assistant',
  content: string,
): DesignMessage {
  return { id, sequence, role, content }
}

describe('designMessagesAfterHandoff', () => {
  it('keeps the route conversation and hides its persisted initial-user duplicate', () => {
    const routeMessages = [
      { role: 'user' as const, content: '论文下载' },
      { role: 'assistant' as const, content: '已理解：需要下载论文。' },
    ]
    const designMessages = [
      designMessage('design-user-1', 1, 'user', '论文下载'),
      designMessage('design-assistant-2', 2, 'assistant', '已生成父级业务流程候选。'),
    ]

    expect(designMessagesAfterHandoff(routeMessages, designMessages)).toEqual([
      designMessages[1],
    ])
  })

  it('does not hide an intentional later repetition of the same user message', () => {
    const routeMessages = [{ role: 'user' as const, content: '论文下载' }]
    const designMessages = [
      designMessage('design-user-1', 1, 'user', '论文下载'),
      designMessage('design-assistant-2', 2, 'assistant', '已生成父级业务流程候选。'),
      designMessage('design-user-3', 3, 'user', '论文下载'),
    ]

    expect(designMessagesAfterHandoff(routeMessages, designMessages)).toEqual([
      designMessages[1],
      designMessages[2],
    ])
  })

  it('keeps the first persisted user message when it was not rendered by the router', () => {
    const routeMessages = [{ role: 'user' as const, content: '上传并分析论文' }]
    const designMessages = [
      designMessage('design-user-1', 1, 'user', '论文下载'),
      designMessage('design-assistant-2', 2, 'assistant', '已生成父级业务流程候选。'),
    ]

    expect(designMessagesAfterHandoff(routeMessages, designMessages)).toEqual(designMessages)
  })

  it('normalizes harmless whitespace when matching the handoff message', () => {
    const routeMessages = [{ role: 'user' as const, content: '论文   下载' }]
    const designMessages = [designMessage('design-user-1', 1, 'user', ' 论文 下载 ')]

    expect(designMessagesAfterHandoff(routeMessages, designMessages)).toEqual([])
  })
})
