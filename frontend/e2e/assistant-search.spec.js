import { expect, test } from '@playwright/test'

test('chat resolves numbered results locally and keeps article content out of follow-ups', async ({ page }) => {
  const day = '2026-12-03'
  await page.clock.setFixedTime(new Date('2026-12-04T12:00:00Z'))
  const stories = ['First headline', 'Second headline'].map((title, index) => ({
    id: index + 1, title, source: 'Publisher', category: 'Tech', published_at: day + 'T14:00:00Z',
    summary_status: index ? 'done' : 'unrequested', url: 'https://example.org/' + index,
  }))
  const requests = []
  const responses = [
    { reply: 'Two stories', articles: stories, search: { day, query: 'headline', publisher: '', sort: 'recent', reading: 'all' } },
    { reply: 'Story 2', reference: { position: 2, target: 'results' } },
    { reply: 'No stored matches', articles: [] },
    { reply: 'Story 1', reference: { position: 1, target: 'results' } },
  ]
  await page.route('**/api/preferences', route => route.fulfill({ json: { onboarded: true, selected_categories: ['Tech'] } }))
  await page.route('**/api/bookmarks', route => route.fulfill({ json: [] }))
  await page.route('**/api/publishers', route => route.fulfill({ json: ['Publisher'] }))
  await page.route('**/api/calendar*', route => route.fulfill({ json: {} }))
  await page.route('**/api/archive/**', route => route.fulfill({ json: { state: 'checked', sources: ['Publisher'] } }))
  await page.route(url => url.pathname === '/api/articles', route => route.fulfill({ json: [...stories].reverse() }))
  await page.route('**/api/chat', route => {
    requests.push(route.request().postDataJSON())
    return route.fulfill({ json: responses.shift() })
  })
  await page.goto('/feed')
  await page.getByRole('button', { name: 'News assistant' }).click()
  const chat = page.getByRole('complementary', { name: 'News assistant' })
  const send = async text => {
    const field = chat.getByRole('textbox')
    await field.fill(text)
    await field.press('Enter')
  }
  await send('Find headlines from yesterday')
  await expect(chat.getByRole('listitem')).toHaveCount(2)
  await send('Show the second one')
  await expect(chat.getByRole('listitem')).toHaveCount(3)
  const result = chat.getByRole('listitem').last()
  await expect(result).toContainText('Second headline')
  await expect(result.getByText('Open summary')).toHaveAttribute('href', '/article/2')
  await expect(result.getByText(/Read original/)).toHaveAttribute('href', stories[1].url)
  expect(requests[1].history).toEqual([{ question: 'Find headlines from yesterday', answer: 'Two stories' }])
  await send('Only from another publisher')
  await expect(chat.getByText('No stored matches')).toBeVisible()
  await send('Show the first one')
  await expect(chat.getByText(/can’t find that number/)).toBeVisible()
  await chat.getByText('View day in calendar').click()
  await expect(chat).toBeHidden()
  await expect(page.getByRole('searchbox')).toHaveValue('headline')
  await expect(page.getByRole('button', { name: 'Thursday, December 3, 2026' })).toHaveAttribute('aria-pressed', 'true')
})
