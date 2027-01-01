import { expect, test } from '@playwright/test'

test('assistant synchronizes bookmarks, reviews removals and batches, and reuses summaries', async ({ page }) => {
  const stories = ['First story', 'Second story'].map((title, i) => ({
    title, id: i + 1, url: 'https://example.org/' + i, category: 'Tech', source: 'Publisher',
    summary_status: i ? 'done' : 'unrequested', published_at: null,
  }))
  const writes = []
  let summaries = 0
  let rejectSave = true
  await page.route('**/api/preferences', route => route.fulfill({ json: { onboarded: true, selected_categories: ['Tech'] } }))
  await page.route('**/api/publishers', route => route.fulfill({ json: ['Publisher'] }))
  await page.route(url => url.pathname === '/api/articles', route => route.fulfill({ json: stories }))
  await page.route(url => url.pathname === '/api/bookmarks', route => {
    const method = route.request().method()
    if (method === 'GET') return route.fulfill({ json: [] })
    if (method === 'PUT' && rejectSave) {
      rejectSave = false
      return route.fulfill({ status: 503, json: {} })
    }
    writes.push(method)
    return route.fulfill({ json: method === 'PUT' ? route.request().postDataJSON() : { status: 'removed' } })
  })
  await page.route('**/api/chat', route => route.fulfill({ json: {
    reply: 'Review the selected articles.',
    proposal: { kind: 'action', operation: 'save', target: 'feed', positions: [1, 2] },
  } }))
  await page.route('**/api/articles/*/summarize', route => {
    summaries++
    stories[0].summary_status = 'pending'
    return route.fulfill({ json: { summary_status: 'pending' } })
  })
  await page.route('**/api/articles/1/progress', route => {
    stories[0].summary_status = 'done'
    return route.fulfill({ json: { stage: 'done', percentage: 100 } })
  })
  await page.goto('/feed')
  const saved = page.getByRole('button', { name: 'Save article: Second story' })
  await expect(saved).toBeEnabled()
  await page.getByRole('button', { name: 'News assistant' }).click()
  const chat = page.getByRole('complementary', { name: 'News assistant' })
  const send = async text => {
    const input = chat.getByRole('textbox')
    await expect(input).toBeEditable()
    await input.fill(text)
    await input.press('Enter')
  }
  await send('Save the second one')
  await expect(chat.getByText('Could not update bookmark', { exact: true })).toBeVisible()
  await expect(saved).toHaveAttribute('aria-pressed', 'false')
  await send('Save it')
  await expect(saved).toHaveAttribute('aria-pressed', 'true')
  await send('Save it')
  await expect(chat.getByText('Saved', { exact: true })).toHaveCount(2)
  await send('Summarize it')
  await expect(chat.getByText('Summary ready')).toBeVisible()
  expect(summaries).toBe(0)
  await send('Remove it')
  const review = chat.getByRole('region', { name: 'Review article action' })
  await expect(review).toContainText('Second story')
  await review.getByText('Cancel').click()
  expect(writes).toEqual(['PUT'])
  await send('Remove it')
  await review.getByText('Confirm').click()
  await expect(saved).toHaveAttribute('aria-pressed', 'false')
  await send('Save both stories in my feed')
  await expect(review).toContainText('First story')
  expect(writes).toEqual(['PUT', 'DELETE'])
  await review.getByText('Confirm').click()
  await expect(saved).toHaveAttribute('aria-pressed', 'true')
  expect(writes).toEqual(['PUT', 'DELETE', 'PUT', 'PUT'])
  await send('Summarize the first story')
  await expect(chat.getByRole('listitem').last().getByText('Open summary')).toHaveAttribute('href', '/article/1')
  await send('Show my saved articles')
  await expect(chat.getByText('View all saved articles')).toHaveAttribute('href', '/profile')
  expect(summaries).toBe(1)
})
