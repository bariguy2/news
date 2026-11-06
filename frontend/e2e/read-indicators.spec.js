import { expect, test } from '@playwright/test'

const timestamp = '2026-10-27T12:00:00Z'
const baseArticle = {
  source: 'Example Source', category: 'Tech', published_at: null,
  summary_status: 'done', read_at: null, original_opened_at: null,
}

async function mockFeed(page, rows) {
  await page.route('**/api/preferences', (route) => route.fulfill({ json: {
    onboarded: true, selected_categories: ['Tech'],
  } }))
  await page.route((url) => url.pathname === '/api/articles', (route) => route.fulfill({ json: rows }))
}

test('independent read badges fit narrow and desktop feed cards', async ({ page }) => {
  const states = [
    { title: 'Neither opened', read: false, original: false },
    { title: 'Summary only', read: true, original: false },
    { title: 'Original only', read: false, original: true },
    { title: 'Both opened', read: true, original: true },
  ]
  const rows = states.map((state, index) => ({ ...baseArticle,
    id: 9100 + index, title: state.title, url: `https://example.com/indicators/${index}`,
    read_at: state.read ? timestamp : null, original_opened_at: state.original ? timestamp : null,
  }))
  await mockFeed(page, rows)
  await page.goto('/feed')
  for (const width of [320, 390, 430, 1280]) {
    await page.setViewportSize({ width, height: 844 })
    for (const state of states) {
      const card = page.getByRole('link', { name: `Open summary: ${state.title}` })
      await expect(card).toBeVisible()
      await expect(card.getByText('Summary read', { exact: true })).toHaveCount(state.read ? 1 : 0)
      await expect(card.getByText('Original opened', { exact: true })).toHaveCount(state.original ? 1 : 0)
      if (state.read) await expect(card).toHaveClass(/story-card-read/)
      else await expect(card).not.toHaveClass(/story-card-read/)
      const bounds = await card.boundingBox()
      for (const badge of await card.locator('.read-badge').all()) {
        const box = await badge.boundingBox()
        expect(box.x).toBeGreaterThanOrEqual(bounds.x)
        expect(box.x + box.width).toBeLessThanOrEqual(bounds.x + bounds.width)
        expect(box.y).toBeGreaterThanOrEqual(bounds.y)
        expect(box.y + box.height).toBeLessThanOrEqual(bounds.y + bounds.height)
      }
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.screenshot({ path: `test-results/news-read-indicators-${width}.png`, fullPage: true })
  }
})

test('keyboard source opens survive a failed save and retry without marking the summary read', async ({ page, context }) => {
  const article = { ...baseArticle, id: 9200, title: 'Keyboard source story',
    summary_status: 'unrequested', url: 'https://example.com/keyboard-source' }
  await mockFeed(page, [article])
  let attempts = 0
  let popups = 0
  const summaryWrites = []
  page.on('popup', () => { popups += 1 })
  page.on('request', (request) => {
    if (/\/api\/articles\/9200\/(read|summarize)$/.test(new URL(request.url()).pathname)) {
      summaryWrites.push(request.url())
    }
  })
  await page.route('**/api/articles/9200/original-opened', async (route) => {
    expect(route.request().method()).toBe('POST')
    attempts += 1
    if (attempts === 1) {
      await route.fulfill({ status: 503, json: { detail: 'Temporary save failure' } })
    } else {
      article.original_opened_at = timestamp
      await route.fulfill({ json: { original_opened_at: timestamp } })
    }
  })
  await context.route(article.url, (route) => route.fulfill({
    contentType: 'text/html', body: '<h1>Original source still opens</h1>',
  }))
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/feed')
  const card = page.locator('.story-card').filter({ has: page.getByRole('heading', { name: article.title }) })
  const source = card.getByRole('link', { name: 'Read original at Example Source' })
  await source.focus()
  const popupPromise = page.waitForEvent('popup')
  await page.keyboard.press('Enter')
  const popup = await popupPromise
  await expect(popup.getByRole('heading', { name: 'Original source still opens' })).toBeVisible()
  await popup.close()
  await expect(card.getByRole('alert')).toContainText('Could not save original-open status')
  await expect(card.getByText('Original opened', { exact: true })).toHaveCount(0)
  await expect(card.getByText('Summary read', { exact: true })).toHaveCount(0)
  await card.getByRole('button', { name: 'Retry saving original-open status' }).click()
  await expect(card.getByText('Original opened', { exact: true })).toBeVisible()
  await expect(card.getByRole('alert')).toHaveCount(0)
  expect(attempts).toBe(2)
  expect(popups).toBe(1)
  await page.reload()
  await expect(card.getByText('Original opened', { exact: true })).toBeVisible()
  await expect(card.getByText('Summary read', { exact: true })).toHaveCount(0)
  await expect(card).not.toHaveClass(/story-card-read/)
  expect(summaryWrites).toEqual([])
})
