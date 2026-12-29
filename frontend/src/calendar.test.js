import { afterEach, expect, it, vi } from 'vitest'
import { draftUrl, followUp, schedule } from './calendar.js'

const article = { title: 'A & B', source: 'News', url: 'https://example.org/a?b=c&d=e', summary_facts: 'Private' }
const event = followUp(article, new Date('2030-04-02T00:55:00+01:00'))
const connection = () => ({ token: 'test', expires: Date.now() + 60000, key: 'test.calendar' })

afterEach(() => {
  vi.unstubAllGlobals()
  localStorage.removeItem('test.calendar')
})

it('encodes the original URL and converts a local follow-up across midnight to UTC', () => {
  const url = new URL(draftUrl(event))
  expect(url.origin).toBe('https://calendar.google.com')
  expect(url.searchParams.get('dates')).toBe('20300401T235500Z/20300402T001000Z')
  expect(url.searchParams.get('details')).toBe('News\n' + article.url)
  expect(url.searchParams.get('text')).toBe('Follow up: A & B')
  expect(JSON.stringify(event)).not.toContain('Private')
})

it('creates one dedicated calendar for concurrent saves and forgets a deleted calendar', async () => {
  const session = connection()
  const fetcher = vi.fn().mockResolvedValueOnce({ ok: true, json: async () => ({ id: 'news@example.org' }) })
    .mockResolvedValue({ ok: true, json: async () => ({ id: 'event' }) })
  vi.stubGlobal('fetch', fetcher)
  await Promise.all([schedule(session, event), schedule(session, { ...event, summary: 'Another story' })])
  expect(fetcher).toHaveBeenCalledTimes(3)
  expect(fetcher.mock.calls[1][0]).toMatch(/news%40example.org\/events$/)
  expect(JSON.parse(fetcher.mock.calls[1][1].body).reminders.overrides).toEqual([{ method: 'popup', minutes: 10 }])
  expect(localStorage.getItem(session.key)).toBe('news@example.org')
  fetcher.mockResolvedValueOnce({ ok: false, status: 404 })
  await expect(schedule(session, event)).rejects.toMatchObject({ status: 404 })
  expect(localStorage.getItem(session.key)).toBeNull()
})

it('never sends an expired token', async () => {
  vi.stubGlobal('fetch', vi.fn())
  await expect(schedule({ ...connection(), expires: 0 }, event)).rejects.toMatchObject({ status: 401 })
  expect(fetch).not.toHaveBeenCalled()
})
