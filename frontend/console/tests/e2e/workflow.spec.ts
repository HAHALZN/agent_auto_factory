import { expect, test } from '@playwright/test'

test('general questions are answered without creating an algorithm task', async ({ page }) => {
  let designTaskRequests = 0
  await page.route('**/builder/api/v1/workspaces/*/design-sessions', async (route) => {
    designTaskRequests += 1
    await route.abort()
  })
  await page.goto('/')

  const goal = page.getByPlaceholder('例如：输入是什么，需要完成什么处理，最终希望得到什么结果……')
  await goal.fill('你好，有哪些业务流程？')
  await goal.press('Enter')

  await expect(page.getByText('任何可描述清楚的业务场景都可以开始构建。')).toBeVisible()
  await expect(page.getByText('当前状态：尚未开始构建流程。')).toBeVisible()
  await expect(page.getByRole('button', { name: '描述业务目标' })).toBeVisible()
  await expect.poll(() => designTaskRequests).toBe(0)
  await expect(page.locator('.processing-banner')).toHaveCount(0)
})

test('page warns when the model API is not configured', async ({ page }) => {
  await page.route('**/builder/api/v1/model-status', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        configured: false,
        mode: 'deterministic',
        model: null,
      }),
    })
  })
  await page.goto('/')

  await expect(page.locator('.model-runtime-chip')).toHaveText('LLM 未配置')
  await expect(page.locator('.model-runtime-warning')).toContainText(
    '系统正在使用关键词规则和确定性规划',
  )
  await expect(page.locator('.model-runtime-warning')).toContainText(
    'LLM_BASE_URL、LLM_MODEL 和 LLM_API_KEY',
  )
})

test('design submission shows an elapsed processing timer', async ({ page }) => {
  await page.route('**/builder/api/v1/workspaces/*/design-sessions', async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 1_200))
    await route.abort()
  })
  await page.goto('/')
  const goal = page.getByPlaceholder('例如：输入是什么，需要完成什么处理，最终希望得到什么结果……')
  await goal.fill('分析上传的论文')
  await goal.press('Enter')

  const processing = page.locator('.processing-banner')
  await expect(processing).toContainText('正在理解需求并生成候选流程')
  await expect(processing).toContainText(/已处理 00:0[01]/)
  await expect(processing).toHaveCount(0, { timeout: 5_000 })
})

test('selected dynamic Agent actively guides a business user through configuration', async ({
  page,
}) => {
  await page.goto('/')
  const goal = page.getByPlaceholder('例如：输入是什么，需要完成什么处理，最终希望得到什么结果……')
  await goal.fill('动态选择通用原子能力完成结构化内容处理')
  await goal.press('Enter')
  await expect(page.getByText('正在预览候选修改')).toBeVisible({ timeout: 30_000 })
  await page.getByRole('button', { name: '应用为新版本' }).click()

  await page
    .locator('.vue-flow__node')
    .filter({ hasText: '受控动态决策' })
    .first()
    .click()
  const advisor = page.locator('.agent-advisor-card')
  await expect(advisor).toContainText('AGENT 配置顾问')
  await expect(advisor).toContainText('第 1 步 / 3')
  await expect(advisor).toContainText('最终负责什么业务目标')

  const composer = page.getByPlaceholder('回答问题，或描述对当前流程、选中节点及开放配置的调整')
  await composer.fill('优先完成患者风险评估，再决定是否生成会诊草稿')
  await composer.press('Enter')
  await expect(page.locator('.proposal-pending-chip')).toBeVisible({ timeout: 30_000 })
  await page.getByRole('button', { name: '应用为新版本' }).click()
  await expect(advisor).toContainText('第 2 步 / 3')
  await expect(advisor).toContainText('最多可以执行多少步')
})

test('candidate controls live beside layout and can discard without changing revision', async ({
  page,
}) => {
  await page.goto('/')
  const goal = page.getByPlaceholder('例如：输入是什么，需要完成什么处理，最终希望得到什么结果……')
  await goal.fill('动态选择通用原子能力完成结构化内容处理')
  await goal.press('Enter')

  const actions = page.locator('.canvas-actions')
  await expect(actions.getByText('候选修改待处理')).toBeVisible({
    timeout: 30_000,
  })
  await expect(actions.getByRole('button', { name: '保存排版' })).toBeVisible()
  await actions.getByRole('button', { name: '查看差异' }).click()
  await expect(page.locator('.canvas-proposal-details')).toContainText(
    '应用后将创建 Revision 1',
  )
  await actions.getByRole('button', { name: '放弃候选' }).click()

  await expect(actions.getByText('候选修改待处理')).toHaveCount(0)
  await expect(page.getByText('已放弃候选修改')).toBeVisible()
  await expect(
    page.locator('.canvas-panel').getByText('当前 Revision 0', { exact: true }),
  ).toBeVisible()
})

test('designer can clarify, confirm, and sandbox a conversational design', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: '对话式 Agent 自动工厂' })).toBeVisible()

  const goal = page.getByPlaceholder('例如：输入是什么，需要完成什么处理，最终希望得到什么结果……')
  await goal.fill('构建结构化内容处理 Agent，根据输入生成符合约束的结果')
  await goal.press('Enter')

  await expect(
    page.locator('.chat-message.assistant').getByText(/高风险的判断阈值是多少？/),
  ).toBeVisible({
    timeout: 30_000,
  })
  await expect(page.getByText('正在预览候选修改')).toBeVisible()
  await page.getByRole('button', { name: '应用为新版本' }).click()
  await expect(page.getByText(/Manifest Revision 1/)).toBeVisible()
  await expect(page.locator('.readiness-panel h2')).toHaveText([
    '需求完整度',
    '沙箱对话',
  ])

  const composer = page.getByPlaceholder('回答问题，或描述对当前流程、选中节点及开放配置的调整')
  await composer.fill('风险分数达到 80')
  await page.getByRole('button', { name: '发送（Enter）' }).click()
  await expect(
    page
      .locator('.chat-message.assistant')
      .getByText('原子能力调用失败或超时时，应该重试、降级还是转人工？'),
  ).toBeVisible({ timeout: 30_000 })

  await composer.fill('能力失败时重试两次，仍失败则转人工')
  await page.getByRole('button', { name: '发送（Enter）' }).click()
  await expect(page.getByText('可确认发布')).toHaveClass(/ready/, {
    timeout: 30_000,
  })

  await page
    .locator('.vue-flow__node')
    .filter({ hasText: '计算颌骨坏死风险' })
    .first()
    .click()
  const composerContext = page.locator('.composer-selection-context')
  await expect(composerContext).toContainText('当前对话对象')
  await expect(composerContext).toContainText('计算颌骨坏死风险')
  await composer.fill('这个节点可以删除么')
  await composer.press('Enter')
  await expect(page.locator('.capability-answer-card')).toContainText('删除影响', {
    timeout: 30_000,
  })
  await expect(page.locator('.capability-answer-card')).toContainText('风险评估')

  await page.getByRole('button', { name: '关闭能力说明' }).click()
  await page
    .locator('.vue-flow__node')
    .filter({ hasText: '提取患者风险画像' })
    .first()
    .click()
  await composer.fill('这个 Agent 负责什么，可以使用哪些能力？')
  await composer.press('Enter')
  await expect(page.locator('.agent-answer-card')).toContainText('职责', {
    timeout: 30_000,
  })
  await expect(page.locator('.agent-answer-card')).toContainText('提取患者风险画像')

  const sandbox = page.getByPlaceholder('输入测试消息，例如：患者使用药物后拔牙创口不愈。')
  await sandbox.fill('肺癌患者使用贝伐珠单抗，拔牙后创口不愈并有骨暴露。')
  await page.getByRole('button', { name: '发送测试消息（Enter）' }).click()
  await expect(page.locator('.sandbox-panel pre')).toContainText('risk_assessment', {
    timeout: 30_000,
  })
  await expect(page.locator('.sandbox-panel pre')).toContainText('rules_fallback')
})

test('designer can click an Agent and change its budget through chat', async ({ page }) => {
  await page.goto('/')
  const goal = page.getByPlaceholder('例如：输入是什么，需要完成什么处理，最终希望得到什么结果……')
  await goal.fill('动态选择通用原子能力完成结构化内容处理')
  await goal.press('Enter')

  await expect(page.getByText('正在预览候选修改')).toBeVisible({
    timeout: 30_000,
  })
  await page.getByRole('button', { name: '应用为新版本' }).click()
  await expect(page.getByText(/Manifest Revision 1/)).toBeVisible()

  await page
    .locator('.vue-flow__node')
    .filter({ hasText: '受控动态决策' })
    .first()
    .click()
  const composer = page.getByPlaceholder('回答问题，或描述对当前流程、选中节点及开放配置的调整')
  await composer.fill('将这个 Agent 的最大步骤设置为 5')
  await composer.press('Enter')

  await expect(page.locator('.proposal-pending-chip')).toBeVisible({ timeout: 30_000 })
  await expect(page.locator('.vue-flow__node.diff-modified')).toBeVisible()
  await page.getByRole('button', { name: '应用为新版本' }).click()
  await expect(page.getByText(/Manifest Revision 2/)).toBeVisible()

  await page
    .locator('.vue-flow__node')
    .filter({ hasText: '受控动态决策' })
    .first()
    .click()
  await composer.fill('这个 Agent 的运行预算是多少？')
  await composer.press('Enter')
  await expect(page.locator('.agent-answer-card')).toContainText('最多 5 步', {
    timeout: 30_000,
  })
})

test('paper QA can remove knowledge analysis and explain node editability', async ({ page }) => {
  await page.goto('/')
  const goal = page.getByPlaceholder('例如：输入是什么，需要完成什么处理，最终希望得到什么结果……')
  await goal.fill('分析上传的论文并生成完整的可追溯分析结果')
  await goal.press('Enter')

  await expect(page.getByText('正在预览候选修改')).toBeVisible({
    timeout: 30_000,
  })
  await page.getByRole('button', { name: '应用为新版本' }).click()
  await expect(page.getByText(/Manifest Revision 1/)).toBeVisible()
  await expect(
    page.locator('.vue-flow__node').filter({ hasText: '构建可审查知识' }),
  ).toBeVisible()

  const composer = page.getByPlaceholder(
    '回答问题，或描述对当前流程、选中节点及开放配置的调整',
  )
  await composer.fill('不包含知识解析，只保留论文结构和章节分析')
  await composer.press('Enter')
  await expect(page.getByText('正在预览候选修改')).toBeVisible({
    timeout: 30_000,
  })
  await expect(
    page.locator('.vue-flow__node').filter({ hasText: '生成章节分析报告' }),
  ).toBeVisible()
  await page.getByRole('button', { name: '应用为新版本' }).click()
  await expect(page.getByText(/Manifest Revision 2/)).toBeVisible()
  await expect(
    page.locator('.vue-flow__node').filter({ hasText: '构建可审查知识' }),
  ).toHaveCount(0)

  await page
    .locator('.vue-flow__node')
    .filter({ hasText: '分析论文章节' })
    .click()
  const selectionPermissions = page.locator('.canvas-panel .selection-permissions')
  await expect(selectionPermissions).toContainText('该节点的修改范围')
  await expect(selectionPermissions).toContainText('分析深度')
  await expect(selectionPermissions).toContainText('需要同时处理依赖')
  await expect(page.locator('.chat-panel .selection-permissions')).toHaveCount(0)
})

test('paper knowledge deletion shows validated related-flow options before applying', async ({
  page,
}) => {
  await page.goto('/')
  const goal = page.getByPlaceholder('例如：输入是什么，需要完成什么处理，最终希望得到什么结果……')
  await goal.fill('分析上传的论文并生成完整的可追溯分析结果')
  await goal.press('Enter')

  await expect(page.getByText('正在预览候选修改')).toBeVisible({
    timeout: 30_000,
  })
  await page.getByRole('button', { name: '应用为新版本' }).click()
  await expect(page.getByText(/Manifest Revision 1/)).toBeVisible()

  const knowledgeNode = page
    .locator('.vue-flow__node')
    .filter({ hasText: '构建可审查知识' })
    .first()
  await knowledgeNode.click()
  await page
    .getByRole('button', { name: '智能删除并分析关联流程' })
    .click()

  const dialog = page.getByRole('dialog', { name: '智能删除影响分析' })
  await expect(dialog).toBeVisible({ timeout: 30_000 })
  await expect(dialog).toContainText('构建知识溯源图')
  await expect(dialog).toContainText('将缺少')
  await expect(dialog).toContainText('改为轻量章节分析')
  await expect(dialog).toContainText('删除 5 个节点')
  await expect(
    page.locator('.vue-flow__node.diff-removed').filter({ hasText: '构建可审查知识' }),
  ).toBeVisible()

  await dialog
    .getByRole('button', { name: '采用该方案并生成候选修改' })
    .first()
    .click()
  await expect(page.locator('.proposal-pending-chip')).toBeVisible({ timeout: 30_000 })
  await page.getByRole('button', { name: '应用为新版本' }).click()
  await expect(page.getByText(/Manifest Revision 2/)).toBeVisible()
  await expect(
    page.locator('.vue-flow__node').filter({ hasText: '构建可审查知识' }),
  ).toHaveCount(0)
  await expect(
    page.locator('.vue-flow__node').filter({ hasText: '生成章节分析报告' }),
  ).toBeVisible()
})
