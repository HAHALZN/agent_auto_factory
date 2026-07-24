import { expect, test } from '@playwright/test'

test('designer can clarify, confirm, and sandbox a conversational design', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: '对话式 Agent 自动工厂' })).toBeVisible()

  const goal = page.getByPlaceholder('例如：读取投诉并分类……')
  await goal.fill('构建 MRONJ 风险评估 Agent，根据患者描述生成结构化评估结果')
  await page.getByRole('button', { name: '开始设计' }).click()

  await expect(
    page.locator('.question-card').getByText('高风险的判断阈值是多少？'),
  ).toBeVisible({
    timeout: 30_000,
  })
  await expect(page.getByText('正在预览候选修改')).toBeVisible()
  await page.getByRole('button', { name: '确认应用' }).click()
  await expect(page.getByText(/Manifest Revision 1/)).toBeVisible()

  const composer = page.getByPlaceholder('回答问题，或用自然语言继续调整流程')
  await composer.fill('风险分数达到 80')
  await page.getByRole('button', { name: '发送（Ctrl + Enter）' }).click()
  await expect(
    page
      .locator('.question-card')
      .getByText('原子能力调用失败或超时时，应该重试、降级还是转人工？'),
  ).toBeVisible({ timeout: 30_000 })

  await composer.fill('能力失败时重试两次，仍失败则转人工')
  await page.getByRole('button', { name: '发送（Ctrl + Enter）' }).click()
  await expect(page.getByText('可确认发布')).toHaveClass(/ready/, {
    timeout: 30_000,
  })

  const sandbox = page.locator('.readiness-panel .code-input')
  await sandbox.fill(
    JSON.stringify({
      message: '肺癌患者使用贝伐珠单抗，拔牙后创口不愈并有骨暴露。',
    }),
  )
  await page.getByRole('button', { name: '运行当前 Revision' }).click()
  await expect(page.locator('.readiness-panel pre')).toContainText('risk_assessment', {
    timeout: 30_000,
  })
  await expect(page.locator('.readiness-panel pre')).toContainText('rules_fallback')
})
