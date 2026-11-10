import { expect, test } from '@playwright/test'

const detail = {
  id: 9001, title: 'Raptors beat the Celtics', category: 'Sports', source: 'Sports Source',
  published_at: null, url: 'https://example.com/raptors', summary_status: 'done',
  read_at: '2026-10-27T12:00:00Z', summary_version_id: 'tag-fixture',
  summary_facts: 'Toronto won the game.', summary_impact: 'The result affects the standings.',
  subcategory_tags: [
    { kind: 'topic', label: 'Basketball', parent: null },
    { kind: 'team', label: 'Toronto Raptors', parent: 'Basketball' },
    { kind: 'team', label: 'Boston Celtics', parent: 'Basketball' },
    { kind: 'country', label: 'Canada', parent: null },
  ],
}

async function mockArticles(page) {
  await page.route('**/api/preferences', (route) => route.fulfill({ json: {
    onboarded: true, selected_categories: ['Sports'], focused_interests: {},
  } }))
  await page.route((url) => url.pathname === '/api/articles', (route) => route.fulfill({ json: [detail, {
    ...detail, id: 9002, title: 'A custom team story', summary_status: 'unrequested', read_at: null,
    subcategory_tags: [{ kind: 'team', label: 'An exceptionally long custom team name that still needs to wrap', parent: 'Basketball' }],
  }] }))
  await page.route('**/api/articles/9001', (route) => route.fulfill({ json: detail }))
}

test('topic, team, and country tags wrap on cards and remain visible in details', async ({ page }) => {
  await mockArticles(page)
  await page.goto('/feed')
  const card = page.getByRole('link', { name: 'Open summary: Raptors beat the Celtics' })
  const raptors = card.locator('.article-tag-team').filter({ hasText: 'Toronto Raptors' })
  const flag = card.locator('.country-flag')
  await expect(flag).toHaveText('🇨🇦')
  const loadedFlagFonts = await page.evaluate(async () =>
    (await document.fonts.load('16px "Article Country Flags"', '🇨🇦')).length)
  expect(loadedFlagFonts).toBeGreaterThan(0)
  for (const width of [320, 390, 430, 1280]) {
    await page.setViewportSize({ width, height: 844 })
    await expect(raptors).toBeVisible()
    await expect(card.getByText('Basketball', { exact: true })).toBeVisible()
    await expect(card.getByText('Boston Celtics', { exact: true })).toBeVisible()
    await expect(card.getByText('Canada', { exact: true })).toBeVisible()
    await expect.poll(() => raptors.locator('img').evaluate((image) => image.naturalWidth)).toBeGreaterThan(0)
    expect(await raptors.locator('img').evaluate((image) => [image.width, image.height])).toEqual([20, 20])
    expect(await raptors.evaluate((element) => getComputedStyle(element).getPropertyValue('--tag-accent').trim())).toMatch(/^#[0-9a-f]{6}$/i)
    for (const article of await page.locator('.story-card').all()) {
      const bounds = await article.boundingBox()
      for (const tag of await article.locator('.article-tag').all()) {
        const box = await tag.boundingBox()
        expect(box.x).toBeGreaterThanOrEqual(bounds.x)
        expect(box.x + box.width).toBeLessThanOrEqual(bounds.x + bounds.width + 1)
      }
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  }
  await card.click()
  await expect(page.getByRole('heading', { name: 'Raptors beat the Celtics' })).toBeVisible()
  const tags = page.getByRole('list', { name: 'Article tags' })
  await expect(tags.getByText('Toronto Raptors')).toBeVisible()
  await expect(tags.getByText('Canada', { exact: true })).toBeVisible()
  await expect(page.getByText('Sports', { exact: true })).toBeVisible()
})

test('failed logos keep readable team names and reserve the mark space', async ({ page }) => {
  await mockArticles(page)
  await page.route('**/team-logos/toronto-raptors.png', (route) => route.abort())
  await page.setViewportSize({ width: 320, height: 844 })
  await page.goto('/feed')
  const badge = page.locator('.article-tag-team').filter({ hasText: 'Toronto Raptors' })
  await expect(badge.locator('img')).toHaveCount(0)
  await expect(badge.getByText('Toronto Raptors')).toBeVisible()
  await expect(badge.locator('.team-mark')).toHaveText('TR')
  expect((await badge.locator('.team-mark').boundingBox()).width).toBe(24)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
})
