import { expect, test } from '@playwright/test'

test('standalone links offer 44px targets without overlapping adjacent actions', async ({ page, context }) => {
  const detail = {
    id: 9901, title: 'Ready article', source: 'Example Source', category: 'Tech',
    published_at: null, url: 'https://example.com/ready', summary_status: 'done',
    summary_facts: 'Verified facts for a readable article.', summary_impact: 'Analysis of why the story matters.',
    read_at: '2026-10-24T12:00:00Z', summary_version_id: 'target-fixture',
  }
  const rows = [detail,
    { ...detail, id: 9902, title: 'Choose an article', url: 'https://example.com/choose', summary_status: 'unrequested' },
    { ...detail, id: 9903, title: 'Retry an article', summary_status: 'failed' },
  ]
  const bookmarks = new Map()
  await page.route((url) => url.pathname === '/api/bookmarks', async (route) => {
    const request = route.request()
    if (request.method() === 'PUT') {
      const saved = { ...request.postDataJSON(), saved_at: '2026-11-04T12:00:00Z' }
      bookmarks.set(saved.url, saved)
      await route.fulfill({ json: saved })
    } else if (request.method() === 'DELETE') {
      bookmarks.delete(new URL(request.url()).searchParams.get('url'))
      await route.fulfill({ json: { status: 'removed' } })
    } else {
      await route.fulfill({ json: [...bookmarks.values()] })
    }
  })
  await page.route('**/api/preferences', (route) => route.fulfill({ json: {
    onboarded: true, selected_categories: ['Tech', 'World', 'Sports', 'Business', 'Science'],
  } }))
  await page.route((url) => url.pathname === '/api/articles', (route) => route.fulfill({ json: rows }))
  await page.route('**/api/articles/9901', (route) => route.fulfill({ json: detail }))
  await page.route('**/api/articles/9902/original-opened', (route) => route.fulfill({ json: {
    original_opened_at: '2026-10-27T12:00:00Z',
  } }))
  await page.route('**/api/articles/9903/progress', (route) => route.fulfill({ json: {
    stage: 'failed', percentage: 0, elapsed_seconds: 0, estimated: false,
  } }))
  await context.route('https://example.com/choose', (route) => route.fulfill({
    contentType: 'text/html', body: '<h1>Original article</h1>',
  }))
  await page.goto('/feed')
  await expect(page.getByRole('heading', { name: 'Choose an article' })).toBeVisible()
  for (const width of [320, 390, 430, 1280]) {
    await page.setViewportSize({ width, height: 844 })
    const layoutAnimating = await page.locator('.story-card').first().evaluate((element) => {
      element.getBoundingClientRect()
      return element.getAnimations().some((animation) => animation instanceof CSSTransition
        && /padding|margin|width|height/.test(animation.transitionProperty))
    })
    expect(layoutAnimating).toBe(false)
    const header = await page.locator('.feed-header').boundingBox()
    const title = await page.getByRole('heading', { name: 'Your briefing', exact: true }).boundingBox()
    const profile = await page.getByRole('button', { name: 'Profile', exact: true }).boundingBox()
    const intro = await page.locator('.feed-header .lede').boundingBox()
    const lineHeight = await page.locator('.feed-header h1').evaluate((element) => parseFloat(getComputedStyle(element).lineHeight))
    expect(title.height).toBeLessThanOrEqual(lineHeight + 1)
    expect(title.x + title.width).toBeLessThanOrEqual(profile.x - 8)
    expect(intro.x).toBeCloseTo(header.x, 0)
    expect(intro.width).toBeLessThanOrEqual(header.width)
    if (width <= 430) expect(intro.width).toBeCloseTo(header.width, 0)
    expect(header.height).toBeLessThan(300)
    await expect(page.locator('.active-categories span')).toHaveCount(5)
    const targets = page.locator('a:visible, button:visible, summary:visible')
    for (const target of await targets.all()) {
      const box = await target.boundingBox()
      const label = await target.getAttribute('aria-label') || await target.innerText()
      expect(box.width, `${label} width at ${width}px`).toBeGreaterThanOrEqual(44)
      expect(box.height, `${label} height at ${width}px`).toBeGreaterThanOrEqual(44)
    }
    for (const actions of await page.locator('.story-card-actions').filter({ has: page.getByRole('link') }).all()) {
      const link = await actions.getByRole('link').boundingBox()
      for (const action of await actions.getByRole('button').all()) {
        const button = await action.boundingBox()
        const overlapWidth = Math.max(0, Math.min(button.x + button.width, link.x + link.width) - Math.max(button.x, link.x))
        const overlapHeight = Math.max(0, Math.min(button.y + button.height, link.y + link.height) - Math.max(button.y, link.y))
        expect(overlapWidth * overlapHeight).toBe(0)
      }
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.screenshot({ path: `test-results/news-link-targets-${width}.png`, fullPage: true })
    if (width === 320 || width === 1280) {
      await page.getByRole('button', { name: 'News assistant' }).click()
      const panel = page.getByRole('complementary', { name: 'News assistant' })
      await expect(panel.getByText('Start a conversation')).toBeVisible()
      await expect(panel.getByRole('textbox')).toBeEnabled()
      await expect(panel.getByRole('button', { name: 'Send message' })).toBeDisabled()
      const box = await panel.boundingBox()
      expect(box.x).toBeGreaterThanOrEqual(0)
      expect(box.x + box.width).toBeLessThanOrEqual(width)
      if (width === 320) expect(box.width).toBe(width)
      else expect(box.width).toBeLessThan(width / 2)
      await page.keyboard.press('Escape')
      await expect(panel).toBeHidden()
    }
  }
  const chatRequests = []
  await page.route('**/api/chat', (route) => {
    chatRequests.push(route.request().postDataJSON())
    return chatRequests.length === 1
      ? route.fulfill({ json: { reply: 'Select a date in the article calendar.' } })
      : route.fulfill({ status: 429, json: { detail: 'chat_daily_limit' } })
  })
  await page.getByRole('button', { name: 'News assistant' }).click()
  const chat = page.getByRole('complementary', { name: 'News assistant' })
  const composer = chat.getByRole('textbox')
  await composer.fill('My unfinished question')
  await chat.getByRole('button', { name: 'How do I find older articles?' }).click()
  await expect(chat.getByText('Select a date in the article calendar.')).toBeVisible()
  expect(chatRequests).toEqual([{ message: 'How do I find older articles?', history: [] }])
  await expect(composer).toHaveValue('My unfinished question')
  await composer.fill('How far back?')
  await chat.getByRole('button', { name: 'Send message' }).click()
  await expect(chat.getByRole('alert')).toContainText('daily chat allowance')
  await expect(composer).toHaveValue('How far back?')
  expect(chatRequests[1]).toEqual({ message: 'How far back?', history: [
    { question: 'How do I find older articles?', answer: 'Select a date in the article calendar.' },
  ] })
  await chat.getByRole('button', { name: 'Close assistant' }).click()
  await page.setViewportSize({ width: 390, height: 844 })
  const original = page.locator('.story-card').filter({ has: page.getByRole('heading', { name: 'Choose an article' }) })
    .getByRole('link', { name: 'Read original at Example Source' })
  await original.scrollIntoViewIfNeeded()
  const popupPromise = page.waitForEvent('popup')
  // Click the left padding, outside the link's text.
  await original.click({ position: { x: 4, y: 22 } })
  const popup = await popupPromise
  await expect(popup).toHaveURL('https://example.com/choose')
  await popup.close()
  await page.getByRole('link', { name: 'Open summary: Ready article' }).click()
  const back = page.getByRole('link', { name: 'Your briefing' })
  await expect(back).toBeVisible()
  for (const width of [320, 390, 430, 1280]) {
    await page.setViewportSize({ width, height: 844 })
    for (const link of await page.getByRole('link').all()) {
      const box = await link.boundingBox()
      expect(box.width).toBeGreaterThanOrEqual(44)
      expect(box.height).toBeGreaterThanOrEqual(44)
    }
  }
  await page.getByRole('link', { name: /Read full article at/ }).focus()
  await page.keyboard.press('Shift+Tab')
  await expect(page.getByRole('button', { name: 'Save article: Ready article' })).toBeFocused()
  await page.keyboard.press('Shift+Tab')
  await expect(back).toBeFocused()
  await expect(back).toHaveCSS('outline-style', 'solid')
  const summaryBookmark = page.getByRole('button', { name: 'Save article: Ready article' })
  await summaryBookmark.click()
  await expect(summaryBookmark).toHaveAttribute('aria-pressed', 'true')
  await back.click({ position: { x: 4, y: 22 } })
  await expect(page).toHaveURL(/\/feed$/)
  await expect(page.getByRole('button', { name: 'Save article: Ready article' })).toHaveAttribute('aria-pressed', 'true')
  const feedBookmark = page.getByRole('button', { name: 'Save article: Choose an article' })
  await feedBookmark.click()
  await expect(feedBookmark).toHaveAttribute('aria-pressed', 'true')
  await page.setViewportSize({ width: 320, height: 844 })
  const profile = page.getByRole('button', { name: 'Profile', exact: true })
  const saved = page.getByRole('link', { name: 'Saved Articles', exact: true })
  await expect(profile).toHaveAttribute('aria-expanded', 'false')
  await expect(saved).toBeHidden()
  await profile.click()
  await expect(page).toHaveURL(/\/feed$/)
  await expect(profile).toHaveAttribute('aria-expanded', 'true')
  const options = page.getByRole('navigation', { name: 'Profile options' })
  await expect(options.getByRole('link', { name: 'Manage Interests' })).toHaveAttribute('href', '/profile/interests')
  await expect(options.getByRole('link', { name: 'Settings' })).toHaveAttribute('href', '/profile/settings')
  await expect(options.getByRole('link', { name: 'Connected Services' })).toHaveAttribute('href', '/profile/services')
  const box = await options.boundingBox()
  expect(box.x).toBeGreaterThanOrEqual(0)
  expect(box.x + box.width).toBeLessThanOrEqual(320)
  expect((await saved.boundingBox()).height).toBeGreaterThanOrEqual(44)
  await page.getByRole('heading', { name: 'Your briefing', exact: true }).click()
  await expect(profile).toHaveAttribute('aria-expanded', 'false')

  await profile.focus()
  await page.keyboard.press('Enter')
  await page.keyboard.press('Tab')
  await expect(saved).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(profile).toBeFocused()
  await expect(saved).toBeHidden()
  await page.keyboard.press('Enter')
  await page.keyboard.press('Tab')
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: 'Saved articles' })).toBeVisible()
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Choose an article' })).toBeVisible()
  const readyCard = page.getByRole('article').filter({ hasText: 'Ready article' })
  await readyCard.getByText('Follow up', { exact: true }).click()
  await readyCard.getByLabel('Start time (local)').fill('2020-01-01T09:00')
  await page.getByRole('button', { name: /Open Google Calendar draft/ }).click()
  await expect(page.getByText('Choose a valid future time.')).toBeVisible()
  await page.getByRole('button', { name: 'Remove saved article: Ready article' }).click()
  await expect(page.getByRole('heading', { name: 'Ready article' })).toHaveCount(0)
  await page.getByRole('link', { name: 'Your briefing' }).click()
  await expect(page.getByRole('button', { name: 'Save article: Ready article' })).toHaveAttribute('aria-pressed', 'false')
})
