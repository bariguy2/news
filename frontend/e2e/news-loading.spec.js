import { expect, test } from '@playwright/test'

test('news loading stays visible while sources fetch, supports reduced motion, and reveals arrivals', async ({ page }) => {
  await page.route('**/api/preferences', (route) => route.fulfill({ json: {
    onboarded: true, selected_categories: ['Sports'],
    focused_interests: { Sports: { topics: ['Golf', 'Soccer', 'Basketball'], teams: {} } },
  } }))
  let releaseInitial
  const initialGate = new Promise((resolve) => { releaseInitial = resolve })
  let requests = 0
  let rows = []
  let collectionState = 'fetching'
  await page.route((url) => url.pathname === '/api/articles', async (route) => {
    requests += 1
    if (requests === 1) await initialGate
    await route.fulfill({ json: rows })
  })
  await page.route('**/api/collection-status', (route) => route.fulfill({ json: { status: collectionState } }))
  try {
    await page.emulateMedia({ reducedMotion: 'no-preference' })
    await page.goto('/feed')
    await expect(page.getByRole('heading', { name: 'Loading your briefing' })).toBeVisible()
    releaseInitial()
    const loading = page.getByRole('region', { name: 'News loading' })
    await expect(page.getByRole('heading', { name: 'Gathering your headlines' })).toBeVisible()
    await expect(loading).toHaveAttribute('aria-busy', 'true')
    await expect(page.getByRole('heading', { name: 'News sources checked.' })).toHaveCount(0)
    for (const width of [320, 390, 1280]) {
      await page.setViewportSize({ width, height: 844 })
      await expect(loading.locator('.news-loading-spinner')).toHaveCSS('animation-name', 'news-loading-spin')
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
      await page.screenshot({ path: `test-results/news-loading-${width}.png`, fullPage: true })
    }
    await page.emulateMedia({ reducedMotion: 'reduce' })
    await expect(loading.locator('.news-loading-spinner')).toHaveCSS('animation-name', 'none')
    for (const line of await loading.locator('.news-loading-line').all()) {
      await expect(line).toHaveCSS('animation-name', 'none')
    }
    collectionState = 'idle'
    await expect(page.getByRole('heading', { name: 'News sources checked.' })).toBeVisible({ timeout: 10_000 })
    await expect(page.getByText('No stories found yet for Golf, Soccer, and Basketball.')).toBeVisible()
    await page.setViewportSize({ width: 320, height: 844 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.screenshot({ path: 'test-results/news-empty-multiple-interests-mobile.png', fullPage: true })
    await expect(loading).toHaveCount(0)
    rows = [{ id: 9500, title: 'The first arriving golf headline', category: 'Sports', source: 'Example Source',
      published_at: null, summary_status: 'unrequested', url: 'https://example.com/first-headline' }]
    await expect(page.getByRole('heading', { name: rows[0].title })).toBeVisible({ timeout: 10_000 })
    await expect(loading).toHaveCount(0)
  } finally {
    releaseInitial()
  }
})
