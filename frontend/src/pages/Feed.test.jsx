import { act, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { getArchiveStatus, requestArchive, getArticles, getCollectionStatus, getPreferences, getPublishers, requestSummary, markArticleRead, markOriginalOpened, getArticleProgress } from '../api.js'
import Feed, { EMPTY_FEED_POLL_MS, POPULATED_FEED_POLL_MS } from './Feed.jsx'


vi.mock('../api.js', () => ({
  requestArchive: vi.fn(),
  getCalendarProgress: vi.fn(async () => ({})),
  getArchiveStatus: vi.fn(async () => ({ state: 'unavailable', sources: [], can_fetch: false })),
  getBookmarks: vi.fn(async () => []),
  saveBookmark: vi.fn(),
  removeBookmark: vi.fn(),
  getArticles: vi.fn(),
  getCollectionStatus: vi.fn(),
  getPublishers: vi.fn(),
  getPreferences: vi.fn(),
  requestSummary: vi.fn(),
  markArticleRead: vi.fn(),
  markOriginalOpened: vi.fn(),
  getArticleProgress: vi.fn(async () => ({ stage: 'queued', percentage: 0, elapsed_seconds: 0, estimated: true })),
}))


describe('feed polling', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    getCollectionStatus.mockReset().mockResolvedValue({ status: 'idle' })
    getPublishers.mockReset().mockResolvedValue(['BBC Sport', 'ESPN Top Headlines'])
    markOriginalOpened.mockReset().mockResolvedValue({ original_opened_at: '2026-10-27T12:00:00Z' })
    getArticleProgress.mockReset().mockResolvedValue({ stage: 'queued', percentage: 0, elapsed_seconds: 0, estimated: true })
    getPreferences.mockResolvedValue({
      onboarded: true,
      selected_categories: ['Tech'],
    })
    getArticles
      .mockResolvedValueOnce([])
      .mockResolvedValue([{
        id: 9,
        title: 'A newly summarized story',
        source: 'Tech Source',
        category: 'Tech',
        published_at: '2026-08-27T12:00:00Z',
        url: 'https://example.com/new-story',
        summary_status: 'done',
      }])
  })

  afterEach(() => {
    vi.clearAllMocks()
    vi.restoreAllMocks()
    vi.useRealTimers()
  })

  it('pauses hidden feed polls and refreshes immediately on return without resetting search', async () => {
    let hidden = false
    vi.spyOn(document, 'hidden', 'get').mockImplementation(() => hidden)
    getArticles.mockReset().mockResolvedValue([])
    const view = render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    fireEvent.change(screen.getByLabelText('Search articles'), { target: { value: 'golf' } })
    await act(async () => { await vi.advanceTimersByTimeAsync(300) })
    const calls = getArticles.mock.calls.length
    hidden = true
    fireEvent(document, new Event('visibilitychange'))
    await act(async () => { await vi.advanceTimersByTimeAsync(60_000) })
    expect(getArticles).toHaveBeenCalledTimes(calls)
    hidden = false
    await act(async () => { fireEvent(document, new Event('visibilitychange')) })
    expect(getArticles).toHaveBeenCalledTimes(calls + 1)
    expect(getArticles).toHaveBeenLastCalledWith(['Tech'], 'golf', expect.any(Object))
    expect(screen.getByLabelText('Search articles')).toHaveValue('golf')
    await act(async () => { await vi.advanceTimersByTimeAsync(EMPTY_FEED_POLL_MS) })
    expect(getArticles).toHaveBeenCalledTimes(calls + 2)
    view.unmount()
    fireEvent(document, new Event('visibilitychange'))
    expect(getArticles).toHaveBeenCalledTimes(calls + 2)
  })

  it('defers the first article request when mounted hidden and finishes initial loading on return', async () => {
    let hidden = true
    vi.spyOn(document, 'hidden', 'get').mockImplementation(() => hidden)
    render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    expect(getArticles).not.toHaveBeenCalled()
    expect(screen.getByRole('heading', { name: 'Loading your briefing' })).toBeVisible()
    hidden = false
    await act(async () => { fireEvent(document, new Event('visibilitychange')) })
    expect(getArticles).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('region', { name: 'News loading' })).not.toBeInTheDocument()
  })

  it('coalesces visibility refreshes with an in-flight request and avoids hidden follow-up calls', async () => {
    let hidden = false
    vi.spyOn(document, 'hidden', 'get').mockImplementation(() => hidden)
    let finish
    getArticles.mockReset().mockImplementationOnce(() => new Promise((resolve) => { finish = resolve }))
      .mockResolvedValue([])
    render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    hidden = true
    fireEvent(document, new Event('visibilitychange'))
    await act(async () => { finish([]) })
    expect(getCollectionStatus).not.toHaveBeenCalled()
    await act(async () => { await vi.advanceTimersByTimeAsync(60_000) })
    expect(getArticles).toHaveBeenCalledTimes(1)
    let finishResume
    getArticles.mockImplementationOnce(() => new Promise((resolve) => { finishResume = resolve }))
    hidden = false
    fireEvent(document, new Event('visibilitychange'))
    hidden = true
    fireEvent(document, new Event('visibilitychange'))
    hidden = false
    fireEvent(document, new Event('visibilitychange'))
    expect(getArticles).toHaveBeenCalledTimes(2)
    await act(async () => { finishResume([]) })
    expect(getArticles).toHaveBeenCalledTimes(3)
    await act(async () => { await vi.advanceTimersByTimeAsync(EMPTY_FEED_POLL_MS) })
    expect(getArticles).toHaveBeenCalledTimes(4)
  })

  it('polls an empty feed quickly, then relaxes after a story appears', async () => {
    const { unmount } = render(
      <MemoryRouter>
        <Feed />
      </MemoryRouter>,
    )

    await act(async () => {})
    expect(screen.getByRole('heading', { name: 'No stories yet' })).toBeVisible()
    expect(screen.queryByRole('region', { name: 'News loading' })).not.toBeInTheDocument()
    expect(getArticles).toHaveBeenCalledTimes(1)

    await act(async () => {
      await vi.advanceTimersByTimeAsync(EMPTY_FEED_POLL_MS)
    })

    expect(screen.getByText('A newly summarized story')).toBeVisible()
    expect(screen.queryByRole('region', { name: 'News loading' })).not.toBeInTheDocument()
    expect(getArticles).toHaveBeenCalledTimes(2)

    await act(async () => {
      await vi.advanceTimersByTimeAsync(POPULATED_FEED_POLL_MS - 1)
    })
    expect(getArticles).toHaveBeenCalledTimes(2)

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1)
    })
    expect(getArticles).toHaveBeenCalledTimes(3)

    unmount()
    await act(async () => {
      await vi.runOnlyPendingTimersAsync()
    })
    expect(getArticles).toHaveBeenCalledTimes(3)
  })

  it('shows a loading screen until the initial request resolves, then shows articles', async () => {
    let finish
    getArticles.mockReset().mockImplementation(() => new Promise((resolve) => { finish = resolve }))
    render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    expect(screen.getByRole('heading', { name: 'Loading your briefing' })).toBeVisible()
    expect(screen.getByRole('region', { name: 'News loading' })).toHaveAttribute('aria-busy', 'true')
    expect(screen.queryByRole('heading', { name: 'No stories yet' })).not.toBeInTheDocument()
    await act(async () => { finish([{ id: 50, title: 'First headline', summary_status: 'unrequested' }]) })
    expect(screen.getByRole('heading', { name: 'First headline' })).toBeVisible()
    expect(screen.queryByRole('region', { name: 'News loading' })).not.toBeInTheDocument()
    expect(getCollectionStatus).not.toHaveBeenCalled()
  })

  it('keeps gathering visible while sources are queued and shows the first available article', async () => {
    getCollectionStatus.mockResolvedValue({ status: 'fetching' })
    render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    expect(screen.getByRole('heading', { name: 'Gathering your headlines' })).toBeVisible()
    expect(screen.queryByRole('heading', { name: 'No stories yet' })).not.toBeInTheDocument()
    await act(async () => { await vi.advanceTimersByTimeAsync(EMPTY_FEED_POLL_MS) })
    expect(screen.getByText('A newly summarized story')).toBeVisible()
    expect(screen.queryByRole('region', { name: 'News loading' })).not.toBeInTheDocument()
    expect(getCollectionStatus).toHaveBeenCalledTimes(1)
  })

  it('stops gathering when collection finishes without matching articles', async () => {
    getArticles.mockReset().mockResolvedValue([])
    getCollectionStatus.mockResolvedValueOnce({ status: 'fetching' }).mockResolvedValue({ status: 'idle' })
    render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    expect(screen.getByRole('heading', { name: 'Gathering your headlines' })).toBeVisible()
    await act(async () => { await vi.advanceTimersByTimeAsync(EMPTY_FEED_POLL_MS) })
    expect(screen.getByRole('heading', { name: 'No stories yet' })).toBeVisible()
    expect(screen.queryByRole('region', { name: 'News loading' })).not.toBeInTheDocument()
  })

  it('replaces gathering with a recoverable error if empty-feed polling fails', async () => {
    getArticles.mockReset().mockResolvedValueOnce([]).mockRejectedValueOnce(new Error('Offline'))
      .mockResolvedValue([{ id: 51, title: 'Recovered headline', summary_status: 'unrequested' }])
    getCollectionStatus.mockResolvedValue({ status: 'fetching' })
    render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    await act(async () => { await vi.advanceTimersByTimeAsync(EMPTY_FEED_POLL_MS) })
    expect(screen.getByRole('alert')).toHaveTextContent('Your briefing could not be loaded')
    expect(screen.queryByRole('region', { name: 'News loading' })).not.toBeInTheDocument()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Try again' })) })
    expect(screen.getByRole('heading', { name: 'Recovered headline' })).toBeVisible()
  })

  it('shows a search miss instead of the collection loader for an empty query result', async () => {
    getArticles.mockReset().mockResolvedValue([])
    getCollectionStatus.mockResolvedValue({ status: 'fetching' })
    render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    expect(screen.getByRole('heading', { name: 'Gathering your headlines' })).toBeVisible()
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search articles' }), { target: { value: 'missing keyword' } })
    await act(async () => { await vi.advanceTimersByTimeAsync(300) })
    expect(screen.getByRole('heading', { name: 'No matching stories' })).toBeVisible()
    expect(screen.queryByRole('region', { name: 'News loading' })).not.toBeInTheDocument()
    expect(getCollectionStatus).toHaveBeenCalledTimes(1)
  })

  it('does not claim collection is active when its status cannot be read', async () => {
    getPreferences.mockResolvedValue({ onboarded: true, selected_categories: ['Sports'],
      focused_interests: { Sports: { topics: ['Golf'], teams: {} } } })
    getArticles.mockReset().mockResolvedValue([])
    getCollectionStatus.mockRejectedValue(new Error('Offline'))
    render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    expect(screen.getByRole('heading', { name: 'No stories yet' })).toBeVisible()
    expect(screen.getByText(/couldn’t confirm whether news sources/)).toBeVisible()
    expect(screen.queryByRole('heading', { name: 'News sources checked.' })).not.toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'News loading' })).not.toBeInTheDocument()
  })

  it.each([
    { topics: ['Golf'], teams: {}, message: 'No Golf stories found yet.' },
    { topics: ['Basketball'], teams: { Basketball: ['Toronto Raptors'] }, message: 'No Toronto Raptors stories found yet.' },
    { topics: ['Golf', 'Tennis'], teams: {}, message: 'No stories found yet for Golf and Tennis.' },
    { topics: ['Golf', 'Soccer', 'Basketball'], teams: {}, message: 'No stories found yet for Golf, Soccer, and Basketball.' },
    { topics: ['Golf', 'Basketball'], teams: { Basketball: ['Toronto Raptors', 'Boston Celtics'] },
      message: 'No stories found yet for Golf, Toronto Raptors, and Boston Celtics.' },
  ])('explains an empty focused feed as "$message" and keeps polling', async ({ topics, teams, message }) => {
    getPreferences.mockResolvedValue({ onboarded: true, selected_categories: ['Sports'],
      focused_interests: { Sports: { topics, teams } } })
    getArticles.mockReset().mockResolvedValue([])
    render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    expect(screen.getByRole('heading', { name: 'News sources checked.' })).toBeVisible()
    expect(screen.getByText(message)).toBeVisible()
    expect(screen.getByText(/New matching stories will appear here/)).toBeVisible()
    await act(async () => { await vi.advanceTimersByTimeAsync(EMPTY_FEED_POLL_MS) })
    expect(getArticles).toHaveBeenCalledTimes(2)
  })

  it('lists interests across selected categories in the empty message', async () => {
    getPreferences.mockResolvedValue({ onboarded: true, selected_categories: ['Sports', 'Business'],
      focused_interests: { Sports: { topics: ['Golf'], teams: {} },
        Business: { topics: ['Energy', 'Healthcare'], teams: {} } } })
    getArticles.mockReset().mockResolvedValue([])
    render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    expect(screen.getByText('No stories found yet for Golf, Energy, and Healthcare.')).toBeVisible()
  })

  it('applies and clears publisher, publication date, and sort together', async () => {
    getArticles.mockReset().mockResolvedValue([])
    render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    screen.getByText('Filter and sort articles').closest('details').open = true
    const publisherSelect = screen.getByLabelText('Publishers')
    const sortSelect = screen.getByLabelText('Sort by')
    expect(publisherSelect).toHaveDisplayValue('All Publishers')
    expect(sortSelect).toHaveDisplayValue('Sort By')
    expect(screen.queryByRole('option', { name: 'All Publishers' })).not.toBeInTheDocument()
    expect(screen.queryByRole('option', { name: 'Sort By' })).not.toBeInTheDocument()
    expect(screen.queryByRole('option', { name: 'Briefing order' })).not.toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Newest published first' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'BBC Sport' })).toBeInTheDocument()
    fireEvent.change(publisherSelect, { target: { value: 'BBC Sport' } })
    fireEvent.change(screen.getByLabelText('Exact date'), { target: { value: '2026-11-01' } })
    fireEvent.change(sortSelect, { target: { value: 'oldest' } })
    expect(getArticles).toHaveBeenCalledTimes(1)
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Apply filters' })) })
    expect(getArticles).toHaveBeenLastCalledWith(['Tech'], '', { publisher: 'BBC Sport', publishedOn: '2026-11-01', sort: 'oldest' })
    await act(async () => { await vi.advanceTimersByTimeAsync(400) })
    expect(screen.getByRole('heading', { name: 'No matching stories' })).toBeVisible()
    expect(getCollectionStatus).toHaveBeenCalledTimes(1)
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Clear filters' })) })
    expect(getArticles).toHaveBeenLastCalledWith(['Tech'], '', { publisher: '', publishedOn: '', sort: 'briefing' })
    expect(sortSelect).toHaveDisplayValue('Sort By')
  })

  it('automatically checks only the settled date and retries a failed archive on demand', async () => {
    vi.setSystemTime(new Date('2026-11-04T12:00:00Z'))
    const day = '2026-11-01'
    getArticles.mockReset().mockResolvedValue([])
    const ready = { state: 'ready', sources: ['TechCrunch'], can_fetch: true }
    getArchiveStatus.mockResolvedValueOnce(ready).mockResolvedValueOnce(ready)
    requestArchive.mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce({
      state: 'checked', sources: ['TechCrunch'], can_fetch: false,
    })
    const savedView = { current: { search: '', calendarOpen: true,
      filters: { publishedOn: day, publisher: '', sort: 'briefing' } } }
    render(<MemoryRouter><Feed savedView={savedView} /></MemoryRouter>)
    await act(async () => {})
    fireEvent.click(screen.getByRole('button', { name: 'Monday, November 2, 2026' }))
    await act(async () => { await vi.advanceTimersByTimeAsync(400) })
    expect(requestArchive).toHaveBeenCalledExactlyOnceWith('2026-11-02', '')
    expect(screen.queryByRole('region', { name: 'News loading' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Retry archive fetch' }))
    expect(screen.getByRole('heading', { name: 'Fetching articles' })).toBeVisible()
    await act(async () => { await vi.advanceTimersByTimeAsync(400) })
    expect(requestArchive).toHaveBeenCalledTimes(2)
    expect(screen.queryByRole('button', { name: 'Retry archive fetch' })).toBeNull()
  })

  it('removes a confirmed original open from Unread even when a poll is stale', async () => {
    vi.setSystemTime(new Date('2026-11-04T12:00:00Z'))
    const day = '2026-11-01'
    const article = { id: 91, title: 'Stored story', source: 'TechCrunch', category: 'Tech',
      summary_status: 'unrequested', url: 'https://example.com/stored', published_at: day + 'T00:00:00Z' }
    getArticles.mockReset().mockResolvedValue([article])
    const savedView = { current: { search: '', calendarOpen: true,
      filters: { publishedOn: day, publisher: '', sort: 'briefing' } } }
    render(<MemoryRouter><Feed savedView={savedView} /></MemoryRouter>)
    await act(async () => {})
    expect(screen.getByText('Stored story')).toBeVisible()
    const panel = screen.getByRole('region', { name: 'News loading' })
    expect(panel).toHaveTextContent('Fetching articles')
    expect(panel.querySelector('.news-loading-preview')).toBeNull()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /^Unread/ })) })
    expect(getArticles).toHaveBeenLastCalledWith(['Tech'], '', expect.objectContaining({
      publishedOn: day, reading: 'unread',
    }))
    await act(async () => { fireEvent.click(screen.getByRole('link', { name: /Read original/ })) })
    expect(screen.queryByText('Stored story')).not.toBeInTheDocument()
  })

  it('renders topic and team tags on both untouched and completed cards', async () => {
    const tags = [{ kind: 'topic', label: 'Basketball', parent: null },
      { kind: 'team', label: 'Toronto Raptors', parent: 'Basketball' }]
    getArticles.mockReset().mockResolvedValue(['unrequested', 'done'].map((status, index) => ({
      id: index + 1, title: `Raptors story ${index}`, source: 'Sports Source', category: 'Sports',
      published_at: null, url: `https://example.com/${index}`, summary_status: status, subcategory_tags: tags,
    })))
    render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    expect(screen.getAllByText('Toronto Raptors')).toHaveLength(2)
    expect(screen.getAllByText('Basketball')).toHaveLength(2)
    expect(screen.getAllByRole('list', { name: 'Article tags' })).toHaveLength(2)
    expect(screen.getByRole('link', { name: 'Open summary: Raptors story 1' })).toHaveAttribute('href', '/article/2')
  })

  it('shows a pending headline, then opens its summary once a poll reports done', async () => {
    const pending = {
      id: 10,
      title: 'An article being summarized',
      source: 'Tech Source',
      category: 'Tech',
      published_at: '2026-08-27T12:00:00Z',
      url: 'https://example.com/pending',
      summary_status: 'pending',
    }
    getArticles.mockReset()
    getArticles.mockResolvedValueOnce([pending]).mockResolvedValue([{ ...pending, summary_status: 'done' }])

    render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})

    expect(screen.getByRole('heading', { name: pending.title })).toBeVisible()
    expect(screen.getByText('Summary in progress')).toBeVisible()
    expect(screen.queryByRole('link', { name: `Open summary: ${pending.title}` })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Read original at Tech Source/ })).toHaveAttribute('href', pending.url)

    await act(async () => { await vi.advanceTimersByTimeAsync(EMPTY_FEED_POLL_MS) })
    expect(screen.queryByText('Summary in progress')).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: `Open summary: ${pending.title}` })).toHaveAttribute('href', '/article/10')
  })

  it('leaves an untouched headline waiting until its summary is requested', async () => {
    const article = { id: 11, title: 'Choose this story', source: 'Tech Source', category: 'Tech',
      published_at: null, url: 'https://example.com/choose', summary_status: 'unrequested' }
    getArticles.mockReset().mockResolvedValue([article])
    let acceptRequest
    requestSummary.mockImplementation(() => new Promise((resolve) => { acceptRequest = resolve }))
    render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    expect(requestSummary).not.toHaveBeenCalled()
    expect(screen.getByText('Would you like an AI summary?')).toBeVisible()
    await act(async () => { await vi.advanceTimersByTimeAsync(EMPTY_FEED_POLL_MS) })
    expect(getArticles).toHaveBeenCalledTimes(1)

    fireEvent.click(screen.getByRole('button', { name: 'Summarize: Choose this story' }))
    expect(screen.getByRole('button', { name: 'Summarize: Choose this story' })).toBeDisabled()
    expect(requestSummary).toHaveBeenCalledExactlyOnceWith(11)
    getArticles.mockResolvedValue([{ ...article, summary_status: 'pending' }])
    await act(async () => { acceptRequest({ summary_status: 'pending' }) })
    expect(screen.getByText('Summary in progress')).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Summarize: Choose this story' })).not.toBeInTheDocument()
    getArticles.mockResolvedValue([{ ...article, summary_status: 'done' }])
    await act(async () => { await vi.advanceTimersByTimeAsync(EMPTY_FEED_POLL_MS) })
    expect(screen.getByRole('link', { name: 'Open summary: Choose this story' })).toHaveAttribute('href', '/article/11')
  })

  it('keeps the choice available when the summary request fails', async () => {
    getArticles.mockReset().mockResolvedValue([{ id: 12, title: 'Retry this story', source: 'Tech Source',
      category: 'Tech', published_at: null, url: 'https://example.com/retry', summary_status: 'failed' }])
    requestSummary.mockRejectedValue(new Error('Offline'))
    render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Retry summary: Retry this story' })) })
    expect(screen.getByRole('alert')).toHaveTextContent('Could not request a summary')
    expect(screen.getByRole('button', { name: 'Retry summary: Retry this story' })).toBeEnabled()
  })

  it('debounces search, polls the current query, and clears no-match results', async () => {
    getArticles.mockReset().mockResolvedValue([{ id: 20, title: 'Searchable story', source: 'Tech Source',
      category: 'Tech', published_at: null, url: 'https://example.com/search', summary_status: 'done' }])
    render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    const input = screen.getByRole('searchbox', { name: 'Search articles' })
    fireEvent.change(input, { target: { value: 'no' } })
    await act(async () => { await vi.advanceTimersByTimeAsync(150) })
    fireEvent.change(input, { target: { value: '  nonexistent  ' } })
    getArticles.mockResolvedValue([])
    await act(async () => { await vi.advanceTimersByTimeAsync(300) })
    expect(getArticles).toHaveBeenCalledTimes(2)
    expect(getArticles).toHaveBeenLastCalledWith(['Tech'], 'nonexistent', expect.objectContaining({ sort: 'briefing' }))
    expect(screen.getByRole('heading', { name: 'No matching stories' })).toBeVisible()
    await act(async () => { await vi.advanceTimersByTimeAsync(EMPTY_FEED_POLL_MS) })
    expect(getArticles).toHaveBeenLastCalledWith(['Tech'], 'nonexistent', expect.objectContaining({ sort: 'briefing' }))
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Clear search' })) })
    expect(input).toHaveValue('')
    expect(getArticles).toHaveBeenLastCalledWith(['Tech'], '', expect.objectContaining({ sort: 'briefing' }))
    expect(screen.getByRole('heading', { name: 'No stories yet' })).toBeVisible()
  })

  it('ignores an older search response after the query changes', async () => {
    let finishOld
    getArticles.mockReset().mockResolvedValueOnce([])
      .mockImplementationOnce(() => new Promise((resolve) => { finishOld = resolve }))
      .mockResolvedValue([])
    render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    const input = screen.getByRole('searchbox', { name: 'Search articles' })
    fireEvent.change(input, { target: { value: 'old' } })
    await act(async () => { await vi.advanceTimersByTimeAsync(300) })
    fireEvent.change(input, { target: { value: 'new' } })
    await act(async () => { await vi.advanceTimersByTimeAsync(300) })
    await act(async () => { finishOld([{ id: 99, title: 'Stale result', summary_status: 'done' }]) })
    expect(screen.queryByText('Stale result')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'No matching stories' })).toBeVisible()
    expect(getArticles).toHaveBeenLastCalledWith(['Tech'], 'new', expect.objectContaining({ sort: 'briefing' }))
  })

  it.each(['unrequested', 'pending', 'failed'])('leaves a %s summary unread after original-source clicks and polling', async (status) => {
    const article = { id: 30, title: 'Original-only story', source: 'Tech Source', category: 'Tech',
      published_at: null, url: 'https://example.com/original', summary_status: status, read_at: null }
    getArticles.mockReset().mockResolvedValue([article])
    markArticleRead.mockResolvedValue({ read_at: '2026-10-09T12:00:00Z' })
    render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    const source = screen.getByRole('link', { name: /Read original/ })
    expect(source).toHaveAttribute('href', article.url)
    expect(source).toHaveAttribute('target', '_blank')
    await act(async () => {
      fireEvent.click(source)
      fireEvent(source, new MouseEvent('auxclick', { bubbles: true, button: 1 }))
      fireEvent.click(source, { ctrlKey: true })
    })
    expect(markArticleRead).not.toHaveBeenCalled()
    expect(markOriginalOpened).toHaveBeenCalledExactlyOnceWith(article.id)
    expect(screen.getByText('Original opened', { exact: true })).toBeVisible()
    expect(screen.queryByText('Summary read', { exact: true })).not.toBeInTheDocument()
    await act(async () => { await vi.advanceTimersByTimeAsync(POPULATED_FEED_POLL_MS) })
    expect(markArticleRead).not.toHaveBeenCalled()
    expect(screen.getByText('Original opened', { exact: true })).toBeVisible()
    expect(screen.queryByText('Summary read', { exact: true })).not.toBeInTheDocument()
    expect(source.closest('.story-card')).not.toHaveClass('story-card-read')
  })

  it.each([
    { label: 'neither opened', read: false, original: false },
    { label: 'summary only', read: true, original: false },
    { label: 'original only', read: false, original: true },
    { label: 'both opened', read: true, original: true },
  ])('renders independent badges for $label without writing either status', async ({ read, original }) => {
    const article = { id: 35, title: 'Independent indicators', source: 'Source', category: 'Tech',
      published_at: null, url: 'https://example.com/indicators', summary_status: 'done',
      read_at: read ? '2026-10-27T12:00:00Z' : null,
      original_opened_at: original ? '2026-10-27T12:01:00Z' : null }
    getArticles.mockReset().mockResolvedValue([article])
    render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    expect(screen.queryAllByText('Summary read', { exact: true })).toHaveLength(read ? 1 : 0)
    expect(screen.queryAllByText('Original opened', { exact: true })).toHaveLength(original ? 1 : 0)
    const card = screen.getByRole('link', { name: 'Open summary: Independent indicators' })
    expect(card.classList.contains('story-card-read')).toBe(read)
    expect(markArticleRead).not.toHaveBeenCalled()
    expect(markOriginalOpened).not.toHaveBeenCalled()
    expect(requestSummary).not.toHaveBeenCalled()
  })

  it('shows Summary read only for completed summaries, even with legacy read timestamps', async () => {
    const legacy = { id: 31, title: 'Original opened earlier', source: 'Tech Source', category: 'Tech',
      published_at: null, url: 'https://example.com/legacy', summary_status: 'unrequested', read_at: '2026-10-09T12:00:00Z' }
    getArticles.mockReset().mockResolvedValue([legacy, { ...legacy, id: 32, title: 'A read summary', summary_status: 'done',
      original_opened_at: '2026-10-27T12:00:00Z' }])
    render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    expect(screen.getAllByText('Summary read', { exact: true })).toHaveLength(1)
    expect(screen.getByText('Original opened', { exact: true })).toBeVisible()
    expect(screen.getByRole('link', { name: 'Open summary: A read summary' })).toHaveClass('story-card-read')
    expect(screen.getByRole('heading', { name: legacy.title }).closest('.story-card')).not.toHaveClass('story-card-read')
    expect(markArticleRead).not.toHaveBeenCalled()
  })

  it('enables a summary in place immediately, preserves order through polling, and sorts on return', async () => {
    const pending = { id: 40, title: 'Immediate summary', source: 'Source', category: 'Tech',
      published_at: '2026-10-22T12:00:00Z', url: 'https://example.com/immediate', summary_status: 'pending' }
    const olderDone = { ...pending, id: 39, title: 'Older ready summary', summary_status: 'done', published_at: '2026-10-21T12:00:00Z' }
    const newerUntouched = { ...pending, id: 42, title: 'New headline', summary_status: 'unrequested', published_at: '2026-10-22T13:00:00Z' }
    let finishRefresh
    getArticles.mockReset().mockResolvedValueOnce([olderDone, newerUntouched, pending])
      .mockImplementationOnce(() => new Promise((resolve) => { finishRefresh = resolve }))
    getArticleProgress.mockResolvedValueOnce({ stage: 'summarizing', percentage: 80 })
      .mockResolvedValue({ stage: 'done', percentage: 100 })
    const view = render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    expect(screen.getAllByRole('heading', { level: 2 }).map((heading) => heading.textContent))
      .toEqual(['Older ready summary', 'New headline', 'Immediate summary'])
    expect(screen.queryByRole('link', { name: 'Open summary: Immediate summary' })).not.toBeInTheDocument()
    await act(async () => { await vi.advanceTimersByTimeAsync(1_000) })
    expect(screen.getByRole('link', { name: 'Open summary: Immediate summary' })).toBeVisible()
    expect(screen.getAllByRole('heading', { level: 2 }).map((heading) => heading.textContent))
      .toEqual(['Older ready summary', 'New headline', 'Immediate summary'])
    expect(getArticles).toHaveBeenCalledTimes(2)
    await act(async () => { finishRefresh([{ ...pending, summary_status: 'done' }, olderDone, newerUntouched]) })
    expect(screen.getAllByRole('heading', { level: 2 }).map((heading) => heading.textContent))
      .toEqual(['Older ready summary', 'New headline', 'Immediate summary'])
    view.unmount()
    getArticles.mockResolvedValue([{ ...pending, summary_status: 'done' }, olderDone, newerUntouched])
    render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    expect(screen.getAllByRole('heading', { level: 2 }).map((heading) => heading.textContent))
      .toEqual(['Immediate summary', 'Older ready summary', 'New headline'])
  })

  it('appends new arrivals during polling and adopts fresh ordering for a new search', async () => {
    const first = { id: 51, title: 'Existing story', source: 'Source', category: 'Tech',
      published_at: '2026-10-22', summary_status: 'unrequested' }
    const newest = { ...first, id: 52, title: 'New arrival', published_at: '2026-10-23' }
    getArticles.mockReset().mockResolvedValueOnce([first]).mockResolvedValue([newest, first])
    render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    await act(async () => { await vi.advanceTimersByTimeAsync(POPULATED_FEED_POLL_MS) })
    expect(screen.getAllByRole('heading', { level: 2 }).map((heading) => heading.textContent))
      .toEqual(['Existing story', 'New arrival'])
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'story' } })
    await act(async () => { await vi.advanceTimersByTimeAsync(300) })
    expect(screen.getAllByRole('heading', { level: 2 }).map((heading) => heading.textContent))
      .toEqual(['New arrival', 'Existing story'])
  })

  it('keeps completion visible when an older in-flight feed poll returns pending', async () => {
    const pending = { id: 41, title: 'Keep completed status', source: 'Source', category: 'Tech',
      published_at: null, url: 'https://example.com/stale-poll', summary_status: 'pending' }
    let finishPoll
    let finishProgress
    getArticles.mockReset().mockResolvedValueOnce([pending])
      .mockImplementationOnce(() => new Promise((resolve) => { finishPoll = resolve }))
      .mockResolvedValue([{ ...pending, summary_status: 'done' }])
    getArticleProgress.mockImplementationOnce(() => new Promise((resolve) => { finishProgress = resolve }))
    const { unmount } = render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    await act(async () => { await vi.advanceTimersByTimeAsync(EMPTY_FEED_POLL_MS) })
    await act(async () => { finishProgress({ stage: 'done', percentage: 100 }) })
    expect(screen.getByRole('link', { name: 'Open summary: Keep completed status' })).toBeVisible()
    await act(async () => { finishPoll([pending]) })
    expect(screen.getByRole('link', { name: 'Open summary: Keep completed status' })).toBeVisible()
    expect(getArticles).toHaveBeenCalledTimes(3)
    unmount()
    await act(async () => { await vi.runOnlyPendingTimersAsync() })
    expect(getArticles).toHaveBeenCalledTimes(3)
  })

  it('serializes a requested refresh with an already running poll', async () => {
    const article = { id: 13, title: 'Concurrent request', source: 'Tech Source', category: 'Tech',
      published_at: null, url: 'https://example.com/concurrent', summary_status: 'unrequested' }
    let finishPoll
    getArticles.mockReset().mockResolvedValueOnce([article])
      .mockImplementationOnce(() => new Promise((resolve) => { finishPoll = resolve }))
      .mockResolvedValue([{ ...article, summary_status: 'done' }])
    requestSummary.mockResolvedValue({ summary_status: 'pending' })
    const { unmount } = render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    await act(async () => { await vi.advanceTimersByTimeAsync(POPULATED_FEED_POLL_MS) })
    expect(getArticles).toHaveBeenCalledTimes(2)
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Summarize: Concurrent request' })) })
    expect(getArticles).toHaveBeenCalledTimes(2)
    await act(async () => { finishPoll([{ ...article, summary_status: 'pending' }]) })
    expect(getArticles).toHaveBeenCalledTimes(3)
    expect(screen.getByRole('link', { name: 'Open summary: Concurrent request' })).toBeVisible()
    unmount()
    await act(async () => { await vi.runOnlyPendingTimersAsync() })
    expect(getArticles).toHaveBeenCalledTimes(3)
  })
})
