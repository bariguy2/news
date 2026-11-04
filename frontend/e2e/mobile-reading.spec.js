import { expect, test } from '@playwright/test'

test('article summaries have a readable mobile layout and support larger text', async ({ page }) => {
  const article = {
    id: 9090,
    title: 'How a new public transport investment could change everyday journeys across the region',
    source: 'RegionalTransportAndInfrastructureReview', category: 'Business',
    published_at: '2026-10-24T12:00:00Z', url: 'https://example.com/transport',
    read_at: '2026-10-24T12:10:00Z', summary_version_id: 'mobile-reading-fixture',
    summary_facts: 'The city has announced a transport investment intended to improve connections between residential neighbourhoods and major employment centres. The proposal includes more frequent services and accessible stops.\n\nResidents will be consulted before the final routes and construction timetable are agreed. Funding and delivery dates remain subject to approval.\n\n- More frequent journeys are proposed during the morning and evening peaks.\n- Accessible stops would make transfers easier for passengers with reduced mobility.\n- Reference: TransportInfrastructureConsultationReference2026PhaseTwoRegionalConnections.',
    summary_impact: 'Reliable transport can make it easier to reach work, education and essential services. The benefit will depend on whether routes meet residents’ needs and whether services remain affordable.\n\nThe announcement alone does not guarantee shorter journeys. Delivery, operating costs and the results of the consultation will determine what changes for passengers.',
  }
  await page.route('**/api/preferences', (route) => route.fulfill({ json: {
    onboarded: true, selected_categories: ['Business'],
  } }))
  await page.route('**/api/articles/9090', (route) => route.fulfill({ json: article }))
  await page.goto('/article/9090')
  await expect(page.getByRole('heading', { name: article.title })).toBeVisible()
  const back = page.getByRole('link', { name: 'Your briefing' })
  const source = page.getByRole('link', { name: /Read full article at/ })
  const bookmark = page.getByRole('button', { name: `Save article: ${article.title}` })
  const facts = page.locator('.facts-section')
  const analysis = page.locator('.impact-panel')
  for (const width of [320, 390, 430]) {
    await page.setViewportSize({ width, height: 844 })
    await expect(facts.getByRole('listitem')).toHaveCount(3)
    for (const control of [back, bookmark, source]) expect((await control.boundingBox()).height).toBeGreaterThanOrEqual(44)
    const typography = await facts.locator('.summary-content > p').first().evaluate((element) => {
      const style = getComputedStyle(element)
      return { size: parseFloat(style.fontSize), line: parseFloat(style.lineHeight) }
    })
    expect(typography.size).toBeGreaterThanOrEqual(17)
    expect(typography.line / typography.size).toBeGreaterThanOrEqual(1.7)
    expect((await facts.boundingBox()).width).toBeGreaterThan(width - 80)
    expect((await analysis.boundingBox()).width).toBeCloseTo((await facts.boundingBox()).width, 0)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.screenshot({ path: `test-results/news-reading-${width}.png`, fullPage: true })
  }
  await page.setViewportSize({ width: 390, height: 844 })
  await page.evaluate(() => { document.documentElement.style.fontSize = '200%' })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await expect(source).toHaveAttribute('href', article.url)
  await page.screenshot({ path: 'test-results/news-reading-large-text.png', fullPage: true })
  await page.evaluate(() => { document.documentElement.style.fontSize = '' })
  await page.setViewportSize({ width: 1280, height: 900 })
  await page.screenshot({ path: 'test-results/news-reading-desktop.png', fullPage: true })
  await page.keyboard.press('Tab')
  await expect(back).toBeFocused()
  await page.keyboard.press('Tab')
  await expect(bookmark).toBeFocused()
  await expect(bookmark).toHaveCSS('outline-style', 'solid')
  await page.keyboard.press('Tab')
  await expect(source).toBeFocused()
  await expect(source).toHaveCSS('outline-style', 'solid')
})
