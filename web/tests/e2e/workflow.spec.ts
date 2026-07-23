import { expect, test } from '@playwright/test'

test('designer can build, revise, review, publish, and run a solution', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Agent Auto Factory' })).toBeVisible()
  await page.getByRole('button', { name: '设计师登录' }).click()
  await expect(page.getByText(/已使用 designer@example.test/)).toBeVisible()
  await page.getByRole('button', { name: '创建需求' }).click()
  await expect(page.getByText('DRAFT', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '分析' }).click()
  await expect(page.getByText('ANALYZED', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '确认' }).click()
  await expect(page.getByText('CONFIRMED', { exact: true })).toBeVisible()

  const version = `1.2.${Math.floor(Date.now() / 1000) % 1_000_000}`
  await page.getByLabel('Solution 版本').fill(version)
  await page.getByRole('button', { name: '生成 Manifest' }).click()
  await expect(
    page.getByRole('heading', { name: `mronj.consultation @ ${version}` }),
  ).toBeVisible({ timeout: 30_000 })
  await expect(page.getByText('Revision 1')).toBeVisible()

  await page.getByLabel('自然语言修改').fill('profile_extract timeout 30 seconds')
  await page.getByRole('button', { name: '生成差异' }).click()
  await expect(page.getByTestId('manifest-diff')).toBeVisible()
  await expect(page.getByTestId('manifest-diff')).toContainText('/nodes/2/timeout_seconds')
  await page.getByRole('button', { name: '确认并创建新 Revision' }).click()
  await expect(page.getByText('Revision 2')).toBeVisible()

  const profileTimeout = page
    .locator('.node-controls label')
    .filter({ hasText: 'profile_extract' })
    .getByRole('spinbutton')
  await profileTimeout.fill('45')
  await profileTimeout.blur()
  await expect(page.getByTestId('manifest-diff')).toContainText('/nodes/2/timeout_seconds')
  await page.getByRole('button', { name: '确认并创建新 Revision' }).click()
  await expect(page.getByText('Revision 3')).toBeVisible()

  await page.getByRole('button', { name: '执行确定性评测' }).click()
  await expect(page.getByText('READY_FOR_REVIEW', { exact: true })).toBeVisible({
    timeout: 30_000,
  })
  await page.getByRole('button', { name: '提交审批' }).click()
  await expect(page.getByText('IN_REVIEW', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '切换独立 Reviewer、批准并发布' }).click()
  await expect(page.getByText('PUBLISHED', { exact: true })).toBeVisible()

  await page.getByRole('button', { name: 'Runtime Lab' }).click()
  await expect(page.getByRole('heading', { name: '执行已发布的锁定版本' })).toBeVisible()
  await page.getByLabel('版本').fill(version)
  await page.getByRole('button', { name: '创建 Run 并订阅 SSE' }).click()
  await expect(page.getByRole('heading', { name: 'SUCCEEDED' })).toBeVisible({ timeout: 15_000 })
  await expect(page.getByText(/mronj\.result\.v1/)).toBeVisible()
  await expect(page.getByText(/rules_fallback/)).toBeVisible()
})
