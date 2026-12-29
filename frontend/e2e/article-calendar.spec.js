import { expect, test } from '@playwright/test'

test.use({ timezoneId: 'America/Toronto' })

test('calendar shows articles from the selected UTC day and restores it after reading', async ({ page }) => {
  await page.clock.setFixedTime(new Date('2026-12-04T00:30:00Z'))
  const recent = {
    id: 9801, title: 'Morning market briefing', source: 'Example News', category: 'Business',
    published_at: '2026-12-04T00:05:00Z', url: 'https://example.com/recent', summary_status: 'done',
    read_at: '2026-12-04T00:15:00Z', summary_facts: 'Facts from the article.', summary_impact: 'Analysis.',
  }
  const earlier = {
    ...recent, id: 9802, title: 'Evening market briefing',
    published_at: '2026-12-03T23:55:00Z', url: 'https://example.com/earlier',
  }
  await page.route('**/api/preferences', (route) => route.fulfill({ json: {
    onboarded: true, selected_categories: ['Business'],
  } }))
  await page.route('**/api/publishers', (route) => route.fulfill({ json: ['Example News'] }))
  await page.route('**/api/bookmarks', (route) => route.fulfill({ json: [] }))
  await page.route('**/api/calendar*', (route) => route.fulfill({ json: {
    '2026-12-03': { total: 1, read: 1 }, '2026-12-04': { total: 1, read: 1 },
  } }))
  await page.route('**/api/archive/**', (route) => route.fulfill({ json: {
    state: 'unavailable', sources: [], can_fetch: false,
  } }))
  await page.route('**/api/articles/9802', (route) => route.fulfill({ json: earlier }))
  let latestQuery
  await page.route((url) => url.pathname === '/api/articles', (route) => {
    latestQuery = new URL(route.request().url()).searchParams
    const on = latestQuery.get('published_on')
    return route.fulfill({ json: latestQuery.get('reading') === 'unread' ? [] : [recent, earlier].filter((article) =>
      !on || article.published_at.startsWith(on)) })
  })

  await page.setViewportSize({ width: 320, height: 844 })
  await page.goto('/feed')
  await expect(page.getByRole('heading', { name: recent.title })).toBeVisible()
  await page.getByRole('searchbox', { name: 'Search articles' }).fill('market')
  await expect.poll(() => latestQuery.get('q')).toBe('market')
  await page.getByText('Filter and sort articles', { exact: true }).click()
  await page.getByLabel('Publishers').selectOption('Example News')
  await page.getByLabel('Published date (UTC)').selectOption('from')
  await page.getByLabel('Start date').fill('2026-12-03')
  await page.getByRole('button', { name: 'Apply filters' }).click()
  await expect.poll(() => latestQuery.get('published_from')).toBe('2026-12-03')

  await page.getByText('Article calendar', { exact: true }).click()
  const dates = page.getByRole('group', { name: 'Publication dates in UTC' })
  const today = dates.getByRole('button', { name: 'Friday, December 4, 2026' })
  const yesterday = dates.getByRole('button', { name: 'Thursday, December 3, 2026' })
  await expect(today).toHaveAttribute('aria-current', 'date')
  for (const width of [320, 1280]) {
    await page.setViewportSize({ width, height: 844 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    expect((await today.boundingBox()).height).toBeGreaterThanOrEqual(44)
  }
  await page.getByRole('button', { name: 'Next month' }).click()
  await expect(page.getByRole('heading', { name: 'January 2027' })).toBeVisible()
  await page.getByRole('button', { name: 'Previous month' }).click()
  await page.getByRole('button', { name: 'Today', exact: true }).click()
  await expect(today).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('heading', { name: recent.title })).toBeVisible()
  await expect(page.getByRole('heading', { name: earlier.title })).toHaveCount(0)

  await today.focus()
  await today.press('ArrowLeft')
  await expect(yesterday).toBeFocused()
  await yesterday.press('Enter')
  await expect(yesterday).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('heading', { name: recent.title })).toHaveCount(0)
  await expect(yesterday).toHaveText('3')
  await expect(yesterday).not.toHaveAttribute('title')
  await expect(yesterday).not.toHaveAttribute('aria-description')
  await page.getByRole('button', { name: 'Unread (0)' }).click()
  await expect(page.getByText(/No unread stories/)).toBeVisible()
  await page.getByRole('button', { name: 'All (1)' }).click()
  await page.getByRole('link', { name: `Open summary: ${earlier.title}` }).click()
  expect(latestQuery.get('published_on')).toBe('2026-12-03')
  expect(latestQuery.has('published_from')).toBe(false)
  expect(latestQuery.get('publisher')).toBe('Example News')
  expect(latestQuery.get('category')).toBe('Business')
  expect(latestQuery.get('q')).toBe('market')
  await page.getByRole('link', { name: 'Your briefing', exact: true }).click()
  await expect(yesterday).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('heading', { name: earlier.title })).toBeVisible()

  await dates.getByRole('button', { name: 'Wednesday, December 2, 2026' }).click()
  await expect(page.getByRole('heading', { name: 'No matching stories' })).toBeVisible()
  await expect(page.getByText(/No available articles match your briefing on Wednesday, December 2/)).toBeVisible()
  await page.getByRole('button', { name: 'All dates', exact: true }).click()
  await expect(page.getByRole('heading', { name: recent.title })).toBeVisible()
  await expect(page.getByRole('heading', { name: earlier.title })).toBeVisible()
  expect(latestQuery.has('published_on')).toBe(false)
  expect(latestQuery.get('publisher')).toBe('Example News')
})

test('automatically fetches an older day and reuses its stored headlines', async ({ page }) => {
  await page.clock.setFixedTime(new Date('2026-12-04T12:00:00Z'))
  const article = {
    id: 9875, title: 'A story from November', source: 'TechCrunch', category: 'Tech',
    published_at: '2026-11-05T15:00:00Z', url: 'https://techcrunch.com/example',
    summary_status: 'unrequested',
  }
  let fetched = false
  let requests = 0
  let finishFetch
  const fetchGate = new Promise((resolve) => { finishFetch = resolve })
  let finishList
  const listGate = new Promise((resolve) => { finishList = resolve })
  await page.route('**/api/preferences', (route) => route.fulfill({ json: {
    onboarded: true, selected_categories: ['Tech'],
  } }))
  await page.route('**/api/bookmarks', (route) => route.fulfill({ json: [] }))
  await page.route('**/api/publishers', (route) => route.fulfill({ json: ['TechCrunch'] }))
  await page.route('**/api/collection-status', (route) => route.fulfill({ json: { status: 'idle' } }))
  await page.route((url) => url.pathname === '/api/articles', async (route) => {
    const match = fetched && new URL(route.request().url()).searchParams.get('published_on') === '2026-11-05'
    if (match) await listGate
    await route.fulfill({ json: match ? [article] : [] })
  })
  await page.route('**/api/calendar*', (route) => route.fulfill({ json: fetched
    ? { '2026-11-05': { total: 1, read: 0 } } : {} }))
  await page.route('**/api/archive/2026-11-05', async (route) => {
    if (route.request().method() === 'POST') {
      requests += 1
      await fetchGate
      fetched = true
    }
    await route.fulfill({ json: { state: fetched ? 'checked' : 'ready', sources: ['TechCrunch'], can_fetch: !fetched } })
  })
  await page.goto('/feed')
  await page.getByText('Article calendar', { exact: true }).click()
  await page.getByRole('button', { name: 'Previous month' }).click()
  const day = page.getByRole('button', { name: 'Thursday, November 5, 2026' })
  await expect(day).toHaveText('5')
  await day.click()
  const fetchButton = page.getByRole('button', { name: 'Fetch articles', exact: true })
  try {
    const panel = page.getByRole('region', { name: 'News loading' })
    await expect(panel).toHaveCount(1)
    await expect(panel.getByRole('heading', { name: 'Fetching articles' })).toBeVisible()
    await expect(panel).toContainText('Thursday, November 5, 2026 (UTC)')
    await expect(panel.locator('.news-loading-spinner')).toBeVisible()
    await expect(panel.locator('.news-loading-card')).toHaveCount(3)
    await expect(day).toHaveText('5')
    await expect(page.getByRole('button', { name: 'All (0)' })).toHaveCount(0)
    await expect(fetchButton).toHaveCount(0)
    finishFetch()
    await expect(page.getByRole('button', { name: 'Unread (1)', exact: true })).toBeVisible()
    await expect(panel).toBeVisible()
    await expect(page.getByText('No matching stories')).toHaveCount(0)
    await expect(day).toHaveText('5')
  } finally {
    finishFetch()
    finishList()
  }
  await expect(page.getByRole('heading', { name: article.title })).toBeVisible()
  await expect(page.getByRole('region', { name: 'News loading' })).toHaveCount(0)
  await expect(page.getByText('Archive sources checked: TechCrunch.')).toBeVisible()
  await page.reload()
  await page.getByText('Article calendar', { exact: true }).click()
  await page.getByRole('button', { name: 'Previous month' }).click()
  await day.click()
  await expect(page.getByRole('heading', { name: article.title })).toBeVisible()
  await expect(fetchButton).toHaveCount(0)
  expect(requests).toBe(1)
})
