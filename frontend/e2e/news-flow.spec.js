import { expect, test } from '@playwright/test'

const backendURL = `http://127.0.0.1:${process.env.NEWS_E2E_BACKEND_PORT ?? '8000'}`

async function expectReadingPosition(card, savedOffset) {
  await expect.poll(() => card.evaluate((element, offset) => {
    const documentTop = element.getBoundingClientRect().top + window.scrollY
    const maxScroll = Math.max(0, document.documentElement.scrollHeight - window.innerHeight)
    // Reordering and card height changes can make the old offset unreachable.
    const expectedScroll = Math.max(0, Math.min(maxScroll, documentTop - offset))
    return Math.abs(window.scrollY - expectedScroll)
  }, savedOffset)).toBeLessThan(4)
}

const interestCases = [
  { category: 'Business', topic: 'Finance & banking', title: 'Selected banking update', excluded: ['Unrelated movie update'] },
  { category: 'Sports', topic: 'Basketball', teams: { Basketball: ['Toronto Raptors'] }, title: 'Selected Raptors update', excluded: ['Unrelated Lakers update', 'Unrelated tennis update'] },
  { category: 'Tech', topic: 'Cybersecurity', title: 'Selected security update', excluded: ['Unrelated gaming update', 'Browser-tested technology story'] },
  { category: 'World', topic: 'Asia', title: 'Selected Asia update', excluded: ['Unrelated Europe update', 'Filtered world story'] },
  { category: 'Science', topic: 'Physics', title: 'Selected physics update', excluded: ['Unrelated medicine update'] },
]


test('onboarding leads to a filtered feed, detail, and source link', async ({ page, context }) => {
  test.setTimeout(45_000)
  const clockStart = new Date('2026-10-27T12:00:00Z')
  // Install before application timers are created. Let them run during onboarding.
  await page.clock.install({ time: clockStart })
  await page.goto('/')

  await expect(page.getByRole('heading', { name: 'What should make your front page?' })).toBeVisible()
  await page.getByRole('checkbox', { name: 'Tech' }).check()
  await page.getByRole('checkbox', { name: 'Business' }).check()
  await page.getByRole('checkbox', { name: 'Sports' }).check()
  await page.getByRole('button', { name: 'Continue' }).click()
  await expect(page.getByRole('heading', { name: 'Make it more your own.' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Science', exact: true })).toHaveCount(0)
  await page.getByRole('checkbox', { name: 'Finance & banking' }).check()
  await page.getByRole('checkbox', { name: 'Artificial intelligence', exact: true }).check()
  await page.getByRole('checkbox', { name: 'Basketball', exact: true }).check()
  await page.getByRole('checkbox', { name: 'Toronto Raptors', exact: true }).check()
  await page.getByRole('textbox', { name: 'Add another basketball team' }).fill('Ottawa BlackJacks')
  await page.getByRole('button', { name: 'Add team' }).click()
  await page.getByRole('button', { name: 'Back to categories' }).click()
  await expect(page.getByRole('checkbox', { name: 'Business' })).toBeChecked()
  await expect(page.getByRole('checkbox', { name: 'Sports' })).toBeChecked()
  await page.getByRole('button', { name: 'Continue' }).click()
  await expect(page.getByRole('checkbox', { name: 'Toronto Raptors' })).toBeChecked()
  await expect(page.getByRole('checkbox', { name: 'Ottawa BlackJacks' })).toBeChecked()
  await expect(page.getByRole('checkbox', { name: 'Finance & banking' })).toBeChecked()
  const beforeSave = await (await page.request.get(`${backendURL}/api/preferences`)).json()
  expect(beforeSave.onboarded).toBe(false)
  await page.screenshot({ path: 'test-results/news-onboarding-interests-desktop.png', fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: 'test-results/news-onboarding-interests-mobile.png', fullPage: false })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await page.setViewportSize({ width: 1280, height: 720 })
  await page.getByRole('button', { name: 'Continue' }).click()
  await expect(page.getByRole('heading', { name: 'How do you like your news?' })).toBeVisible()
  await page.getByRole('radio', { name: 'Conversational' }).check()
  await page.getByRole('radio', { name: 'Brief' }).check()
  await page.getByRole('radio', { name: 'Mixed' }).check()
  await page.getByRole('button', { name: 'Back to topics' }).click()
  await expect(page.getByRole('checkbox', { name: 'Finance & banking' })).toBeChecked()
  await expect(page.getByRole('checkbox', { name: 'Toronto Raptors' })).toBeChecked()
  await page.getByRole('button', { name: 'Continue' }).click()
  await expect(page.getByRole('radio', { name: 'Conversational' })).toBeChecked()
  await expect(page.getByRole('radio', { name: 'Brief' })).toBeChecked()
  await expect(page.getByRole('radio', { name: 'Mixed' })).toBeChecked()
  const preview = page.locator('.style-preview')
  const typedTextLength = () => preview.locator('.typing-preview-visible').evaluateAll((elements) =>
    elements.reduce((total, element) => total + element.textContent.length, 0))
  const fullPreviewLength = await preview.locator('.typing-preview-reserve').evaluateAll((elements) =>
    elements.reduce((total, element) => total + element.textContent.length, 0))
  const initialTyped = await typedTextLength()
  const previewHeight = (await preview.boundingBox()).height
  await expect.poll(typedTextLength, { timeout: 1_000 }).toBeGreaterThan(initialTyped)
  expect(await typedTextLength()).toBeLessThan(fullPreviewLength)
  expect((await preview.boundingBox()).height).toBe(previewHeight)
  await page.screenshot({ path: 'test-results/news-summary-preview-typing.png', fullPage: true })
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await expect(preview.locator('[data-typing="true"]')).toHaveCount(0)
  expect(await typedTextLength()).toBe(fullPreviewLength)
  await page.getByRole('radio', { name: 'Bullet points' }).check()
  await expect(preview.locator('[data-typing="true"]')).toHaveCount(0)
  await page.getByRole('radio', { name: 'Mixed' }).check()
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await expect(preview.locator('[data-typing="true"]')).toHaveCount(0, { timeout: 5_000 })
  await page.screenshot({ path: 'test-results/news-summary-style-desktop.png', fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: 'test-results/news-summary-style-mobile.png', fullPage: true })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await page.setViewportSize({ width: 1280, height: 720 })
  const savedPreferences = page.waitForResponse((response) => response.request().method() === 'POST'
    && new URL(response.url()).pathname === '/api/preferences')
  await page.getByRole('button', { name: 'Build my briefing' }).click()
  const preferences = await (await savedPreferences).json()
  expect(preferences.summary_style).toEqual({ tone: 'conversational', length: 'brief', format: 'mixed' })
  expect(preferences.focused_interests).toEqual({
    Business: { topics: ['Finance & banking'], teams: {} },
    Tech: { topics: ['Artificial intelligence'], teams: {} },
    Sports: { topics: ['Basketball'], teams: { Basketball: ['Toronto Raptors', 'Ottawa BlackJacks'] } },
  })

  await expect(page).toHaveURL(/\/feed$/)
  await expect(page.getByRole('heading', { name: 'Your briefing', level: 1, exact: true })).toBeVisible()
  await expect(page.locator('.story-list h2').first()).toHaveText('Technology story you can choose')
  await expect(page.getByText('Browser-tested technology story')).toBeVisible()
  await expect(page.getByText('Technology story awaiting a summary')).toBeVisible()
  await expect(page.getByText('Summary in progress')).toBeVisible()
  await expect(page.getByRole('link', { name: /Read original at Pending Source/ })).toHaveAttribute('href', 'https://example.com/pending-story')
  await expect(page.getByRole('link', { name: /Open summary: Technology story awaiting a summary/ })).toHaveCount(0)
  await page.screenshot({ path: 'test-results/news-feed-pending.png', fullPage: true })
  await expect(page.getByText('Filtered world story')).not.toBeVisible()
  await expect(page.getByRole('heading', { name: 'Selected Raptors update' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Unrelated Lakers update' })).toHaveCount(0)
  await expect(page.getByRole('heading', { name: 'Unrelated tennis update' })).toHaveCount(0)
  await expect(page.getByRole('heading', { name: 'Unrelated movie update' })).toHaveCount(0)
  await expect(page.getByRole('heading', { name: 'Unrelated gaming update' })).toHaveCount(0)

  const readyCard = page.getByRole('link', { name: 'Open summary: Browser-tested technology story' })
  const readyProgress = readyCard.getByRole('progressbar')
  const pendingProgress = page.getByRole('progressbar', { name: 'Summary progress for Technology story awaiting a summary' })
  const untouchedCard = page.locator('.story-card').filter({ has: page.getByRole('heading', { name: 'Technology story you can choose' }) })
  const desktopProgressBox = await readyProgress.boundingBox()
  expect(desktopProgressBox.width).toBeGreaterThan(desktopProgressBox.height * 5)
  await expect(readyCard.locator('.article-progress-ring-value')).toBeHidden()
  for (const width of [320, 390, 430]) {
    await page.setViewportSize({ width, height: 844 })
    await expect(readyProgress).toHaveAttribute('aria-valuenow', '100')
    await expect(readyCard.locator('.article-progress-ring-value')).toBeVisible()
    const ring = await readyProgress.boundingBox()
    expect(ring.width).toBeCloseTo(ring.height, 1)
    await expect(readyProgress).toHaveCSS('border-radius', '50%')
    const activeBar = await pendingProgress.boundingBox()
    expect(activeBar.width).toBeGreaterThan(activeBar.height * 5)
    const summarizeTarget = await untouchedCard.getByRole('button', { name: /Summarize/ }).boundingBox()
    const originalTarget = await untouchedCard.getByRole('link', { name: /Read original/ }).boundingBox()
    const cardBox = await untouchedCard.boundingBox()
    for (const target of [summarizeTarget, originalTarget]) {
      expect(target.width).toBeGreaterThanOrEqual(44)
      expect(target.height).toBeGreaterThanOrEqual(44)
      expect(target.x).toBeGreaterThanOrEqual(cardBox.x)
      expect(target.x + target.width).toBeLessThanOrEqual(cardBox.x + cardBox.width)
    }
    // Larger targets can wrap with different system fonts. Both arrangements
    // must preserve the action gap instead of forcing an undersized single row.
    const horizontalGap = Math.max(originalTarget.x - summarizeTarget.x - summarizeTarget.width,
      summarizeTarget.x - originalTarget.x - originalTarget.width)
    const verticalGap = Math.max(originalTarget.y - summarizeTarget.y - summarizeTarget.height,
      summarizeTarget.y - originalTarget.y - originalTarget.height)
    expect(Math.max(horizontalGap, verticalGap)).toBeGreaterThanOrEqual(7)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
    await page.screenshot({ path: `test-results/news-compact-feed-${width}.png`, fullPage: true })
  }
  await page.setViewportSize({ width: 1280, height: 720 })
  await expect(readyCard.locator('.article-progress-ring-value')).toBeHidden()

  const search = page.getByRole('searchbox', { name: 'Search articles' })
  await search.fill('BROWSER-TESTED')
  await expect(page.getByRole('heading', { name: 'Technology story awaiting a summary' })).toHaveCount(0)
  await expect(page.getByRole('link', { name: /Open summary: Browser-tested technology story/ })).toBeVisible()
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: 'test-results/news-search-mobile.png', fullPage: true })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await search.fill('no-such-news-keyword')
  await expect(page.getByRole('heading', { name: 'No matching stories' })).toBeVisible()
  await page.getByRole('button', { name: 'Clear search' }).click()
  await expect(page.getByRole('heading', { name: 'Technology story awaiting a summary' })).toBeVisible()
  await page.setViewportSize({ width: 1280, height: 720 })

  await context.route('https://example.com/pending-story', (route) => route.fulfill({
    contentType: 'text/html', body: '<h1>Original pending story</h1>',
  }))
  const pendingCard = page.locator('.story-card').filter({ has: page.getByRole('heading', { name: 'Technology story awaiting a summary' }) })
  const pendingPopupPromise = page.waitForEvent('popup')
  await pendingCard.getByRole('link', { name: /Read original/ }).click()
  const pendingPopup = await pendingPopupPromise
  await expect(pendingPopup).toHaveURL('https://example.com/pending-story')
  await pendingPopup.close()
  await expect(pendingCard.getByText('Original opened', { exact: true })).toBeVisible()
  await expect(pendingCard.getByText('Summary read', { exact: true })).toHaveCount(0)
  await page.reload()
  const persistedPreferences = await (await page.request.get(`${backendURL}/api/preferences`)).json()
  expect(persistedPreferences.focused_interests).toEqual(preferences.focused_interests)
  expect(persistedPreferences.summary_style).toEqual(preferences.summary_style)
  await expect(pendingCard.getByText('Summary read', { exact: true })).toHaveCount(0)
  await expect(pendingCard.getByText('Original opened', { exact: true })).toBeVisible()
  const afterSourceOpen = await (await page.request.get(`${backendURL}/api/articles`)).json()
  expect(afterSourceOpen.find((article) => article.url === 'https://example.com/pending-story').read_at).toBeNull()
  expect(afterSourceOpen.find((article) => article.url === 'https://example.com/pending-story').original_opened_at).toBeTruthy()
  await expect(pendingCard.getByText('Summary in progress')).toBeVisible()

  const searchedFeed = page.waitForResponse((response) => new URL(response.url()).pathname === '/api/articles'
    && new URL(response.url()).searchParams.get('q') === 'Technology')
  await search.fill('Technology')
  await searchedFeed
  const choice = page.getByRole('button', { name: 'Summarize: Technology story you can choose' })
  await expect(choice).toBeVisible()
  await expect(page.getByRole('link', { name: 'Open summary: Technology story you can choose' })).toHaveCount(0)
  const browsingOrder = await page.locator('.story-list h2').allTextContents()
  await choice.click()
  // Hold one stale list response: completion must enable the card without it.
  let delayedFeedResponse = false
  let releaseFeedResponse
  await page.route((url) => url.pathname === '/api/articles', async (route) => {
    const response = await route.fetch()
    const rows = await response.json()
    if (!delayedFeedResponse && rows.some((row) => row.id === 4 && row.summary_status === 'pending')) {
      delayedFeedResponse = true
      await new Promise((resolve) => { releaseFeedResponse = resolve })
    }
    await route.fulfill({ response })
  })
  const progress = page.getByRole('progressbar', { name: 'Summary progress for Technology story you can choose' })
  await expect(progress).toHaveAttribute('aria-valuenow', '18', { timeout: 10_000 })
  await expect(progress).toHaveAttribute('aria-valuenow', '43', { timeout: 10_000 })
  const fill = progress.locator('.article-progress-fill')
  await expect(fill).toHaveCSS('transition-duration', '0.8s')
  // Capture actual interpolation between two backend-reported percentages.
  const animatedPercent = await fill.evaluate((element) => new Promise((resolve) => {
    requestAnimationFrame(() => requestAnimationFrame(() => {
      resolve(element.getBoundingClientRect().width / element.parentElement.getBoundingClientRect().width * 100)
    }))
  }))
  expect(animatedPercent).toBeGreaterThan(18)
  expect(animatedPercent).toBeLessThan(43)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await expect(fill).toHaveCSS('transition-duration', '0s')
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: 'test-results/news-article-progress-mobile.png', fullPage: true })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await expect(progress).toHaveAttribute('aria-valuenow', '100', { timeout: 10_000 })
  try {
    expect(delayedFeedResponse).toBe(true)
    await expect(page.getByRole('link', { name: 'Open summary: Technology story you can choose' })).toBeVisible({ timeout: 1_000 })
    await expect(page.locator('.story-list h2')).toHaveText(browsingOrder)
    await expect(progress).toHaveCSS('border-radius', '50%')
  } finally {
    releaseFeedResponse?.()
  }
  await page.setViewportSize({ width: 390, height: 600 })
  await expect(page.getByRole('heading', { name: 'Summary processing' })).toHaveCount(0)
  const chosenSummary = page.getByRole('link', { name: 'Open summary: Technology story you can choose' })
  // Save a reading offset near the top of the card for the return visit.
  // Minimal scrolling can leave it so low that restoring it needs scrollY < 0.
  await chosenSummary.evaluate((element) => element.scrollIntoView({ block: 'start', behavior: 'instant' }))
  const chosenOffset = (await chosenSummary.boundingBox()).y
  expect(await page.evaluate(() => window.scrollY)).toBeGreaterThan(0)
  await chosenSummary.click()
  await expect(page.getByText('Requested facts are ready.')).toBeVisible()
  await expect(page.locator('.facts-section').getByRole('listitem')).toHaveText('Requested facts are ready.')
  await expect(page.locator('.impact-panel').getByRole('list')).toHaveCount(0)
  await expect(page.getByText('Requested impact is ready.')).toBeVisible()
  await expect(page.getByText('Summary read', { exact: true })).toBeVisible()
  expect(await page.evaluate(() => window.scrollY)).toBe(0)
  await page.goBack()
  await expect(page).toHaveURL(/\/feed$/)
  await expect(search).toHaveValue('Technology')
  await expect(page.getByRole('link', { name: 'Open summary: Technology story you can choose' })).toBeVisible()
  await expect(page.locator('.story-list h2').first()).toHaveText('Technology story you can choose')
  await expectReadingPosition(chosenSummary, chosenOffset)
  await expect(page.getByRole('link', { name: 'Open summary: Technology story you can choose' }).getByText('Summary read', { exact: true })).toBeVisible()
  await page.screenshot({ path: 'test-results/news-feed-choice.png', fullPage: true })

  await page.setViewportSize({ width: 1280, height: 720 })
  // This synthetic target is beyond the 45-second test budget, so command
  // latency cannot turn it into a past timestamp. No real-time wait is added.
  const summaryPauseTime = new Date(clockStart.getTime() + 60_000)
  await page.clock.pauseAt(summaryPauseTime)
  expect(await page.evaluate(() => Date.now())).toBe(summaryPauseTime.getTime())
  const originalSummary = page.getByRole('link', { name: /Open summary: Browser-tested technology story/ })
  await originalSummary.evaluate((element) => element.scrollIntoView({ block: 'start', behavior: 'instant' }))
  const originalOffset = (await originalSummary.boundingBox()).y
  await originalSummary.click()

  await expect(page).toHaveURL(/\/article\/1$/)
  await expect(page.getByRole('heading', { name: 'Browser-tested technology story' })).toBeVisible()
  const summaryTyping = page.locator('.typing-preview-visible')
  await expect(summaryTyping).toHaveCount(2)
  const factsHeight = (await page.locator('.facts-section').boundingBox()).height
  await expect(summaryTyping.first()).toHaveText('')
  await page.clock.runFor(144)
  const partialFacts = await summaryTyping.first().textContent()
  expect(partialFacts.length).toBeGreaterThan(0)
  expect(partialFacts.length).toBeLessThan('The verified facts are visible in the browser.'.length)
  const partialAnalysis = await summaryTyping.last().textContent()
  expect(partialAnalysis.length).toBeGreaterThan(0)
  expect(partialAnalysis.length).toBeLessThan('The impact explanation is visually distinct and available.'.length)
  await expect(summaryTyping.last()).toHaveAttribute('data-typing', 'true')
  expect((await page.locator('.facts-section').boundingBox()).height).toBe(factsHeight)
  await page.screenshot({ path: 'test-results/news-detail-typing-desktop.png', fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: 'test-results/news-detail-typing-mobile.png', fullPage: true })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await page.setViewportSize({ width: 1280, height: 720 })
  await page.clock.runFor(2_000)
  await expect(summaryTyping).toHaveCount(0)
  await page.clock.resume()
  await expect(page.getByText('The verified facts are visible in the browser.')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Why it matters' })).toBeVisible()
  await expect(page.getByText('The impact explanation is visually distinct and available.')).toBeVisible()
  await expect(page.getByText('Summary read', { exact: true })).toBeVisible()
  await page.getByRole('link', { name: /Your briefing/ }).click()
  await expect(search).toHaveValue('Technology')
  await expect(originalSummary).toBeVisible()
  await expectReadingPosition(originalSummary, originalOffset)
  await originalSummary.click()
  await expect(page.getByText('The verified facts are visible in the browser.')).toBeVisible()
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Browser-tested technology story' })).toBeVisible()
  await expect(page.locator('.typing-preview-text')).toHaveCount(0)
  await expect(page.getByText('The verified facts are visible in the browser.')).toBeVisible()

  const sourceLink = page.getByRole('link', { name: /Read full article at Browser Source/ })
  await expect(sourceLink).toHaveAttribute('href', 'https://example.com/original-story')
  await expect(sourceLink).toHaveAttribute('target', '_blank')
  await expect(sourceLink).toHaveAttribute('rel', 'noopener noreferrer')
  await page.screenshot({ path: 'test-results/news-detail.png', fullPage: true })

  await context.route('https://example.com/original-story', (route) => route.fulfill({
    contentType: 'text/html',
    body: '<title>Original story</title><h1>Original story</h1>',
  }))
  const popupPromise = page.waitForEvent('popup')
  await sourceLink.click()
  const popup = await popupPromise
  await expect(popup).toHaveURL('https://example.com/original-story')
  await popup.close()
  await expect(page.getByText('Original opened', { exact: true })).toBeVisible()

  await page.goto('/')
  await expect(page).toHaveURL(/\/feed$/)
  await expect(page.getByText('Browser-tested technology story')).toBeVisible()
  const readCard = page.getByRole('link', { name: /Open summary: Browser-tested technology story/ })
  await expect(readCard.getByText('Summary read', { exact: true })).toBeVisible()
  await expect(readCard.getByText('Original opened', { exact: true })).toBeVisible()
  await page.reload()
  await expect(readCard.getByText('Summary read', { exact: true })).toBeVisible()
  await expect(readCard.getByText('Original opened', { exact: true })).toBeVisible()
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: 'test-results/news-read-mobile.png', fullPage: true })

  await page.goto('/article/4')
  await expect(page.getByText('Requested facts are ready.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Summarize again' })).toHaveCount(0)
  await page.screenshot({ path: 'test-results/news-hosted-detail-mobile.png', fullPage: true })
  const apiBase = `http://127.0.0.1:${process.env.NEWS_E2E_BACKEND_PORT ?? '8000'}`
  const forbidden = await page.request.post(`${apiBase}/api/articles/4/summarize?regenerate=true`)
  expect(forbidden.status()).toBe(403)
  const reused = await page.request.post(`${apiBase}/api/articles/4/summarize`)
  expect(await reused.json()).toEqual({ summary_status: 'done' })
  await page.reload()
  await expect(page.getByText('Requested facts are ready.')).toBeVisible()
})

for (const selection of interestCases) {
  test(`saved ${selection.category} details restrict the real feed after reload`, async ({ page }) => {
    const focused = { [selection.category]: { topics: [selection.topic], teams: selection.teams ?? {} } }
    const saved = await page.request.post(`${backendURL}/api/preferences`, {
      data: { selected_categories: [selection.category], focused_interests: focused },
    })
    expect(saved.ok()).toBe(true)
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto('/feed')
    await expect(page.locator('.story-list h2')).toHaveText([selection.title])
    for (const title of selection.excluded) await expect(page.getByRole('heading', { name: title, exact: true })).toHaveCount(0)
    const rows = await (await page.request.get(`${backendURL}/api/articles?category=${selection.category}`)).json()
    expect(rows.map((row) => row.title)).toEqual([selection.title])
    expect(rows[0]).not.toHaveProperty('raw_excerpt')
    expect(rows[0].subcategory_tags).toContainEqual({ kind: 'topic', label: selection.topic, parent: null })
    await expect(page.getByRole('list', { name: 'Article topics and teams' }).getByText(selection.topic, { exact: true })).toBeVisible()
    await page.reload()
    await expect(page.locator('.story-list h2')).toHaveText([selection.title])
    expect((await (await page.request.get(`${backendURL}/api/preferences`)).json()).focused_interests).toEqual(focused)
    if (selection.category === 'Sports') {
      const teamBadge = page.locator('.article-tag-team').filter({ hasText: 'Toronto Raptors' })
      await expect(teamBadge).toBeVisible()
      const logo = teamBadge.locator('img')
      await expect(logo).toHaveAttribute('src', '/team-logos/toronto-raptors.png')
      await expect.poll(() => logo.evaluate((image) => image.naturalWidth)).toBeGreaterThan(0)
      await page.screenshot({ path: 'test-results/news-focused-sports-mobile.png', fullPage: true })
    }
    // Clearing details restores the broad category without deleting any articles.
    const cleared = await page.request.post(`${backendURL}/api/preferences`, {
      data: { selected_categories: [selection.category] },
    })
    expect(cleared.ok()).toBe(true)
    await page.reload()
    for (const title of selection.excluded) await expect(page.getByRole('heading', { name: title, exact: true })).toBeVisible()
  })
}

test('live card height changes keep the reading headline steady on mobile', async ({ page }) => {
  let complete = false
  let rejectSummary
  const rows = Array.from({ length: 20 }, (_, index) => ({ id: index + 1,
    title: `Mobile reading story ${index + 1}`, source: 'Example Source', category: 'Tech',
    published_at: '2026-10-24T12:00:00Z', url: `https://example.com/mobile-${index + 1}`,
    summary_status: index === 0 ? 'pending' : 'unrequested', read_at: null }))
  await page.setViewportSize({ width: 390, height: 600 })
  await page.clock.install()
  await page.route('**/api/preferences', (route) => route.fulfill({ json: { onboarded: true, selected_categories: ['Tech'] } }))
  await page.route((url) => url.pathname === '/api/articles', (route) => route.fulfill({
    json: rows.map((row) => row.id === 1 && complete ? { ...row, summary_status: 'done' } : row),
  }))
  await page.route('**/api/articles/1/progress', (route) => route.fulfill({ json: {
    stage: complete ? 'done' : 'summarizing', percentage: complete ? 100 : 40,
    elapsed_seconds: 5, estimated: !complete,
  } }))
  await page.route('**/api/articles/2/summarize', async (route) => {
    await new Promise((resolve) => { rejectSummary = resolve })
    await route.fulfill({ status: 503, json: { detail: 'Fixture request failed' } })
  })
  await page.goto('/feed')
  await page.getByRole('button', { name: 'Summarize: Mobile reading story 2', exact: true }).click()
  try {
    await expect.poll(() => Boolean(rejectSummary)).toBe(true)
    const reading = page.getByRole('heading', { name: 'Mobile reading story 7', exact: true })
    await reading.scrollIntoViewIfNeeded()
    await page.clock.runFor(250)
    await expect(page.locator('.story-list')).toHaveCSS('overflow-anchor', 'none')
    const offset = (await reading.boundingBox()).y
    const before = await page.evaluate(() => window.scrollY)
    await page.screenshot({ path: 'test-results/news-stable-scroll-before.png' })

    complete = true
    await page.clock.runFor(1_000)
    await expect(page.getByRole('link', { name: 'Open summary: Mobile reading story 1' })).toBeAttached()
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBeLessThan(before)
    await expect.poll(async () => Math.abs((await reading.boundingBox()).y - offset)).toBeLessThan(2)
    await page.screenshot({ path: 'test-results/news-stable-scroll-complete.png' })

    const afterCompletion = await page.evaluate(() => window.scrollY)
    rejectSummary()
    await expect(page.getByRole('alert')).toHaveText('Could not request a summary. Please try again.')
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(afterCompletion)
    await expect.poll(async () => Math.abs((await reading.boundingBox()).y - offset)).toBeLessThan(2)
    await page.screenshot({ path: 'test-results/news-stable-scroll-error.png' })

    const beforeWheel = await page.evaluate(() => window.scrollY)
    await page.mouse.wheel(0, 240)
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(beforeWheel)
    await page.clock.runFor(250)
    expect(await page.evaluate(() => window.scrollY)).toBeGreaterThan(beforeWheel)
  } finally {
    rejectSummary?.()
  }
})
