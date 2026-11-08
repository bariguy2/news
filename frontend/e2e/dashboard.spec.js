import { expect, test } from '@playwright/test'

const backendURL = `http://127.0.0.1:${process.env.NEWS_E2E_BACKEND_PORT ?? '8000'}`

test('operator dashboard is private and source controls persist through reports', async ({ page }) => {
  expect((await page.request.get(`${backendURL}/api/operator/report`)).status()).toBe(401)
  await page.goto('/admin')
  await page.getByLabel('Password', { exact: true }).fill('dashboard-browser-fixture')
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Source health' })).toBeVisible()
  const firstSource = page.getByRole('row').filter({ has: page.getByRole('button', { name: 'Disable', exact: true }) }).first()
  const name = await firstSource.getByRole('rowheader').innerText()
  await firstSource.getByRole('button', { name: 'Disable', exact: true }).click()
  await expect(page.getByRole('region', { name: 'Confirm recovery action' })).toBeVisible()
  await page.getByRole('button', { name: 'Confirm action' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Action result: disabled' })).toBeVisible()
  const disabled = page.getByRole('row').filter({ hasText: name.split('\n')[0] }).first()
  await expect(disabled.getByRole('button', { name: 'Enable', exact: true })).toBeVisible()
  await disabled.getByRole('button', { name: 'Enable', exact: true }).click()
  await page.getByRole('button', { name: 'Confirm action' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Action result: enabled' })).toBeVisible()
  for (const width of [320, 390, 430, 1280]) {
    await page.setViewportSize({ width, height: 844 })
    for (const tab of ['Service health', 'Activity']) {
      await page.getByRole('button', { name: tab, exact: true }).click()
      await expect(page.getByRole('heading', {
        name: tab === 'Service health' ? 'Source health' : 'Summary viewing time by article', exact: true,
      })).toBeVisible()
      // Expanded chart tables must stay within the page as well.
      for (const summary of await page.getByText('View chart data', { exact: true }).all()) {
        await summary.click()
      }
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        `${tab} must fit the ${width}px viewport`).toBe(true)
    }
  }
  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('button', { name: 'Service health', exact: true }).click()
  const sources = page.getByRole('region', { name: 'Source health data', exact: true })
  // Enter the region by keyboard: focus() after a pointer click does not imply
  // :focus-visible. The closed generation-chart disclosure precedes this table.
  await page.getByText('View chart data', { exact: true }).last().focus()
  await page.keyboard.press('Tab')
  await expect(sources).toBeFocused()
  await expect(sources).toHaveCSS('outline-style', 'solid')
  await page.keyboard.press('ArrowRight')
  await expect.poll(() => sources.evaluate((element) => element.scrollLeft)).toBeGreaterThan(0)
  await page.screenshot({ path: 'test-results/dashboard-mobile.png', fullPage: true })
  await page.getByRole('button', { name: 'Activity', exact: true }).click()
  await expect(page.getByText('Recently active sessions')).toBeVisible()
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByLabel('Password', { exact: true })).toBeVisible()
  expect((await page.request.get(`${backendURL}/api/operator/report`)).status()).toBe(401)
})

test('a summary view records aggregate activity and browser opt-out removes session details', async ({ page }) => {
  const preferencesBefore = await (await page.request.get(`${backendURL}/api/preferences`)).json()
  const readingArticleBefore = await (await page.request.get(`${backendURL}/api/articles/1`)).json()
  // This test exercises real activity storage, not onboarding. Reader bootstrap
  // is scoped to this browser so the shared fixture remains fresh for news-flow.
  await page.route('**/api/preferences', (route) => route.request().method() === 'GET'
    ? route.fulfill({ json: { onboarded: true, selected_categories: ['World'] } })
    : route.continue())
  await page.goto('/article/9003')
  await page.bringToFront()
  await expect(page.getByRole('heading', { name: 'Activity measurement story' })).toBeVisible()
  await expect.poll(async () => (await page.context().cookies()).some((cookie) => cookie.name === 'news_activity')).toBe(true)
  await page.waitForTimeout(1200)
  const timingSaved = page.waitForResponse((response) => response.url().includes('/api/activity/events')
    && response.request().postData()?.includes('view_time'))
  await page.getByRole('link', { name: /Your briefing/ }).click()
  await timingSaved
  await page.goto('/admin')
  await page.getByLabel('Password', { exact: true }).fill('dashboard-browser-fixture')
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await page.getByRole('button', { name: 'Activity', exact: true }).click()
  await expect(page.getByRole('link', { name: 'Article 9003', exact: true })).toBeVisible({ timeout: 20000 })
  await page.goto('/feed')
  await page.getByText('Activity privacy', { exact: true }).click()
  await page.getByRole('checkbox', { name: /Allow anonymous activity/ }).uncheck()
  await expect.poll(async () => (await page.context().cookies()).some((cookie) => cookie.name === 'news_activity')).toBe(false)
  expect(await (await page.request.get(`${backendURL}/api/preferences`)).json()).toEqual(preferencesBefore)
  const readingArticleAfter = await (await page.request.get(`${backendURL}/api/articles/1`)).json()
  expect(readingArticleAfter.read_at).toEqual(readingArticleBefore.read_at)
  expect(readingArticleAfter.original_opened_at).toEqual(readingArticleBefore.original_opened_at)
})
