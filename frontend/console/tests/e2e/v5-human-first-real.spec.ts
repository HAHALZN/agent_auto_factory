import { expect, test } from '@playwright/test'

test('V5 Human-first release is resumable through real APIs', async ({ page }) => {
  const legacyProductRequests: string[] = []
  let runId = ''
  page.on('request', (request) => {
    const url = request.url()
    if ((url.includes('/api/v2/') && !url.endsWith('/api/v2/auth/local-token')) || url.includes('/api/v4/')) {
      legacyProductRequests.push(url)
    }
  })
  page.on('response', async (response) => {
    if (response.request().method() === 'POST' && response.url().match(/\/api\/v5\/workflow-releases\/[^/]+\/runs$/)) {
      const body = await response.json() as { id: string }
      runId = body.id
    }
  })

  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'V5 Workflow Console' })).toBeVisible()
  await page.getByLabel('Workflow ID').fill('v5_human_first_demo')
  await page.getByLabel('Revision').fill('1')
  await page.getByRole('button', { name: '加载 Revision' }).click()
  await expect(page.getByText('V5 Human-first Demo')).toBeVisible()
  await page.getByRole('button', { name: '创建 Human-first Build' }).click()
  await expect(page.locator('[data-v5-build-review] [data-coverage="HUMAN_COVERED"]').first()).toBeVisible()
  await expect(page.locator('[data-v5-build-review] [data-execution-mode="HUMAN_ONLY"]')).toHaveCount(3)
  await page.getByRole('button', { name: '编译不可变 Release' }).click()
  await expect(page.getByText(/Release .* Snapshot/)).toBeVisible()
  await page.getByLabel('Run input JSON').fill('{"query":"human-first workflow systems"}')
  await page.getByRole('button', { name: '启动 Human-first Run' }).click()
  await expect.poll(() => runId).not.toBe('')

  await page.locator('[data-section="human-tasks"]').click()
  await completeAction(page, '{"sources":"source-1"}')

  await openAvailableTask(page)
  await page.getByRole('button', { name: '领取 Action' }).click()
  await expect(page.getByText('Action Contract')).toBeVisible()
  await expect(page.getByText('SLA', { exact: true })).toBeVisible()
  await page.getByLabel('Action standard output JSON').fill('{"wrong":"draft"}')
  await page.getByRole('button', { name: '提交标准输出' }).click()
  await expect(page.locator('[data-task-kind="ACTION_WORK"]')).toContainText('NEEDS_REVISION')
  await expect(page.getByText('返工历史')).toBeVisible()
  await page.getByLabel('Action standard output JSON').fill('{"draft":"evidence-backed draft"}')
  await page.getByRole('button', { name: '提交标准输出' }).click()

  await openAvailableTask(page)
  await page.getByRole('button', { name: '领取决策' }).click()
  await page.getByLabel('approve').check()
  await page.getByRole('button', { name: '确认分支' }).click()
  await completeAction(page, '{"approved_report":"final approved human-first report"}')

  await page.locator('[data-section="v5-workflows"]').click()
  await page.getByRole('button', { name: '运行调试' }).click()
  await page.getByLabel('Run ID').fill(runId)
  await page.getByRole('button', { name: '加载 Debugger' }).click()
  const debuggerView = page.locator('[data-v5-runtime-debugger]')
  await expect(debuggerView).toContainText('COMPLETED')
  await expect(debuggerView.locator('.debug-grid > section').filter({ has: page.getByRole('heading', { name: 'Action Executions' }) }).locator('article')).toHaveCount(3)
  await expect(debuggerView.locator('.debug-grid > section').filter({ has: page.getByRole('heading', { name: 'Checkpoints' }) }).locator('article')).toHaveCount(2)
  await expect(debuggerView.locator('.debug-grid > section').filter({ has: page.getByRole('heading', { name: 'Locked Invocations' }) }).locator('article')).toHaveCount(0)
  expect(legacyProductRequests).toEqual([])
})

async function openAvailableTask(page: import('@playwright/test').Page): Promise<void> {
  await page.getByRole('button', { name: '刷新' }).click()
  const card = page.locator('.task-queue .task-card').first()
  await expect(card).toBeVisible()
  await card.click()
}

async function completeAction(page: import('@playwright/test').Page, output: string): Promise<void> {
  await openAvailableTask(page)
  await page.getByRole('button', { name: '领取 Action' }).click()
  await page.getByLabel('Action standard output JSON').fill(output)
  await page.getByRole('button', { name: '提交标准输出' }).click()
}
