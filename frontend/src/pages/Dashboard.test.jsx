import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from '../App.jsx'

const emptyReport = {
  database: 'healthy', observed_at: '2026-11-08T12:00:00Z',
  workers: { collector: { state: 'unknown' }, summaries: { state: 'idle' } },
  article_status_counts: { failed: 2 }, queue: { processing: 0, unknown_request_times: 0 },
  window: { from: '2026-11-08', days: 1 }, series: [], metrics: {}, budgets: [],
  ai_attempts: [], sources: [{ feed_id: 1, name: 'Fixture source', category: 'World', enabled: 1, selected: true, state: 'healthy' }],
  failed_article_ids: [7, 8], recent_feed_failures: [], recent_ai_non_success: [],
  actions: [], active_sessions: 0, viewing: [],
}
const response = (body, status = 200) => ({ ok: status < 400, status, json: async () => body })
const renderAdmin = () => render(<MemoryRouter initialEntries={['/admin']}><App /></MemoryRouter>)

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks() })

describe('operator dashboard', () => {
  it('refreshes reporting recovery without erasing the earlier measurement gap', async () => {
    const failure = '2026-11-08T10:54:04Z'
    let state = 'degraded'
    vi.stubGlobal('fetch', vi.fn(async (url) => response(url.endsWith('/session') ? { csrf: 'csrf' }
      : { ...emptyReport, telemetry_last_failure: failure,
        telemetry: { state, last_failure_at: failure, recovered_at: '2026-11-08T10:55:00Z' } })))
    renderAdmin()
    await screen.findByText(/Recovery has not yet been observed/)
    fireEvent.click(screen.getByRole('button', { name: 'Refresh report' }))
    await screen.findByText(/Recovery has not yet been observed/)
    state = 'recovered'
    fireEvent.click(screen.getByRole('button', { name: 'Refresh report' }))
    await screen.findByText('Reporting recovered — earlier measurements may be missing')
    expect(screen.queryByText(/Recovery has not yet been observed/)).not.toBeInTheDocument()
    state = 'degraded'
    fireEvent.click(screen.getByRole('button', { name: 'Refresh report' }))
    await screen.findByText(/Recovery has not yet been observed/)
    expect(screen.queryByText('Reporting recovered — earlier measurements may be missing')).not.toBeInTheDocument()
  })

  it('does not imply recovery when an older backend only supplies failure history', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url) => response(url.endsWith('/session') ? { csrf: 'csrf' }
      : { ...emptyReport, telemetry_last_failure: '2026-11-08T10:54:04Z' })))
    renderAdmin()
    await screen.findByText(/Recovery status is unavailable from this backend/)
    expect(screen.queryByText('Reporting recovered — earlier measurements may be missing')).not.toBeInTheDocument()
  })

  it('can sign in even when reader preferences are unavailable', async () => {
    const fetcher = vi.fn(async (url) => {
      if (url.endsWith('/session')) return response({}, 401)
      if (url.endsWith('/login')) return response({ csrf: 'csrf' })
      if (url.includes('/report')) return response(emptyReport)
      throw new Error('Reader preferences must not be fetched')
    })
    vi.stubGlobal('fetch', fetcher)
    renderAdmin()
    fireEvent.change(await screen.findByLabelText('Password'), { target: { value: 'operator password' } })
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    await screen.findByRole('heading', { name: 'Source health' })
    expect(fetcher.mock.calls.some(([url]) => url.includes('preferences'))).toBe(false)
    expect(screen.getAllByText('Not measured').length).toBeGreaterThan(0)
  })

  it('requires an explicit review step and sends the protected bounded action', async () => {
    const fetcher = vi.fn(async (url) => response(url.endsWith('/session') ? { csrf: 'csrf' }
      : url.endsWith('/actions') ? { outcome: 'queued:2' } : emptyReport))
    vi.stubGlobal('fetch', fetcher)
    renderAdmin()
    fireEvent.click(await screen.findByRole('button', { name: 'Review failed-summary retry' }))
    expect(screen.getByText(/AI usage may be incurred/)).toBeVisible()
    expect(fetcher.mock.calls.some(([url]) => url.endsWith('/actions'))).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'Confirm action' }))
    await screen.findByText('Action result: queued:2')
    const [, options] = fetcher.mock.calls.find(([url]) => url.endsWith('/actions'))
    expect(options.headers['X-CSRF-Token']).toBe('csrf')
    expect(JSON.parse(options.body)).toMatchObject({ kind: 'retry_failed', article_ids: [7, 8] })
  })

  it('pauses hidden polling and marks retained observations stale on an outage', async () => {
    vi.useFakeTimers()
    let fail = false
    let hidden = false
    vi.spyOn(document, 'hidden', 'get').mockImplementation(() => hidden)
    const fetcher = vi.fn(async (url) => url.endsWith('/session') ? response({ csrf: 'csrf' })
      : fail ? response({ detail: 'Database unavailable' }, 503) : response(emptyReport))
    vi.stubGlobal('fetch', fetcher)
    renderAdmin()
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    const before = fetcher.mock.calls.length
    hidden = true
    await act(async () => { await vi.advanceTimersByTimeAsync(45000) })
    expect(fetcher).toHaveBeenCalledTimes(before)
    fail = true; hidden = false
    await act(async () => { document.dispatchEvent(new Event('visibilitychange')) })
    expect(screen.getByRole('alert')).toHaveTextContent('current health is unknown')
    expect(screen.getByRole('alert')).toHaveTextContent('stale observations')
    expect(screen.getByRole('button', { name: 'Refresh', exact: true })).toBeDisabled()
  })

  it('labels browser activity as sessions and missing viewing times honestly', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url) => response(url.endsWith('/session') ? { csrf: 'csrf' } : emptyReport)))
    renderAdmin()
    fireEvent.click(await screen.findByRole('button', { name: 'Activity', exact: true }))
    await waitFor(() => expect(screen.getByText('Recently active sessions')).toBeVisible())
    expect(screen.getByText(/Browser sessions are not people/)).toBeVisible()
    expect(screen.getByText('Not measured')).toBeVisible()
  })
})
