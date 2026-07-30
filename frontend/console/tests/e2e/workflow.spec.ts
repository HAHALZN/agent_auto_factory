import { expect, test } from '@playwright/test'

test.beforeEach(async ({ page }) => {
  await page.route('**/control/api/v2/auth/local-token', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ access_token: 'cookie-session', expires_in: 3600 }),
    })
  })
})

test('thin console renders the algorithm-owned Agent Session', async ({ page }) => {
  await page.route('**/control/api/v2/agent-session-turn-streams', async (route) => {
    const history = Array.from({ length: 36 }, (_, index) => ({
      id: `history-${index + 1}`,
      role: index % 2 === 0 ? 'user' : 'assistant',
      content: `历史需求澄清消息 ${index + 1}：用于验证长对话不会把输入框顶出页面。`,
      kind: 'message',
      requirement_revision: 1,
      created_at: null,
    }))
    const session = {
      id: 'session-1',
      workspace_id: 'd9f1669a-2c37-5abc-8354-3aab123eff0c',
      phase: 'CLARIFICATION',
      messages: [
        ...history,
        { id: 'message-1', role: 'user', content: '创建每周文献监测 Agent', kind: 'message', requirement_revision: 1, created_at: null },
        { id: 'message-2', role: 'assistant', content: '我已记录业务目标，接下来只确认会影响流程的关键事实。', kind: 'clarification', requirement_revision: 1, created_at: null },
      ],
      requirement_context: {
        session_id: 'session-1', revision: 1,
        facts: [{ id: 'fact-1', key: 'goal.business_outcome', namespace: 'goal', value: '每周文献监测', value_type: 'string', scope: 'global', status: 'confirmed', confidence: 1, revision: 1 }],
      },
      understanding: { business_goal: '每周文献监测' },
      solution: null,
      pending_decision: null,
      draft: null,
      sandbox_run: null,
      release: null,
      events: [],
    }
    await route.fulfill({
      status: 201,
      contentType: 'text/event-stream',
      body: `event: session.status\ndata: ${JSON.stringify({ stage: 'understanding', label: '正在理解业务目标' })}\n\nevent: assistant.delta\ndata: ${JSON.stringify({ message_id: 'message-2', delta: '正在整理…' })}\n\nevent: session.completed\ndata: ${JSON.stringify({ session })}\n\n`,
    })
  })
  await page.goto('/')

  await expect(page.getByRole('heading', { name: '今天想创建什么？' })).toBeVisible()
  const composer = page.getByPlaceholder('描述你想创建的 AI Agent…')
  await composer.fill('创建每周文献监测 Agent')
  await page.getByRole('button', { name: '发送' }).click()

  await expect(page.getByText('我已记录业务目标，接下来只确认会影响流程的关键事实。')).toBeVisible()
  await expect(page.getByRole('button', { name: '能力中心' })).toBeVisible()

  const thread = page.locator('.message-thread')
  await expect(thread).toBeVisible()
  await expect.poll(async () => thread.evaluate((element) => element.scrollHeight > element.clientHeight)).toBe(true)
  await expect.poll(async () => thread.evaluate((element) => Math.abs(element.scrollHeight - element.clientHeight - element.scrollTop) < 3)).toBe(true)

  const compactComposer = page.locator('.composer-wrap.compact')
  await expect(compactComposer).toBeVisible()
  const composerBox = await compactComposer.boundingBox()
  const viewport = page.viewportSize()
  expect(composerBox).not.toBeNull()
  expect(viewport).not.toBeNull()
  expect(composerBox!.y + composerBox!.height).toBeLessThanOrEqual(viewport!.height)
})
