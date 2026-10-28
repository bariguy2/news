import { act, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { getArticles, getPreferences, requestSummary, markArticleRead, markOriginalOpened, getArticleProgress } from '../api.js'
import Feed, { EMPTY_FEED_POLL_MS, POPULATED_FEED_POLL_MS } from './Feed.jsx'


vi.mock('../api.js', () => ({
  getArticles: vi.fn(),
  getPreferences: vi.fn(),
  requestSummary: vi.fn(),
  markArticleRead: vi.fn(),
  markOriginalOpened: vi.fn(),
  getArticleProgress: vi.fn(async () => ({ stage: 'queued', percentage: 0, elapsed_seconds: 0, estimated: true })),
}))


describe('feed polling', () => {
  beforeEach(() => {
    vi.useFakeTimers()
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
    vi.useRealTimers()
  })

  it('polls an empty feed quickly, then relaxes after a story appears', async () => {
    const { unmount } = render(
      <MemoryRouter>
        <Feed />
      </MemoryRouter>,
    )

    await act(async () => {})
    expect(screen.getByRole('heading', { name: 'No stories yet' })).toBeVisible()
    expect(screen.queryByText('Loading headlines…')).not.toBeInTheDocument()
    expect(getArticles).toHaveBeenCalledTimes(1)

    await act(async () => {
      await vi.advanceTimersByTimeAsync(EMPTY_FEED_POLL_MS)
    })

    expect(screen.getByText('A newly summarized story')).toBeVisible()
    expect(screen.queryByText('Loading headlines…')).not.toBeInTheDocument()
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

  it('explains an empty feed restricted by saved detailed interests and keeps polling', async () => {
    getPreferences.mockResolvedValue({ onboarded: true, selected_categories: ['Sports'],
      focused_interests: { Sports: { topics: ['Basketball'], teams: { Basketball: ['Toronto Raptors'] } } } })
    getArticles.mockReset().mockResolvedValue([])
    render(<MemoryRouter><Feed /></MemoryRouter>)
    await act(async () => {})
    expect(screen.getByRole('heading', { name: 'No stories match your interests yet' })).toBeVisible()
    expect(screen.getByText(/New matching stories will appear here/)).toBeVisible()
    await act(async () => { await vi.advanceTimersByTimeAsync(EMPTY_FEED_POLL_MS) })
    expect(getArticles).toHaveBeenCalledTimes(2)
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
    expect(screen.getAllByRole('list', { name: 'Article topics and teams' })).toHaveLength(2)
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
    expect(getArticles).toHaveBeenLastCalledWith(['Tech'], 'nonexistent')
    expect(screen.getByRole('heading', { name: 'No matching stories' })).toBeVisible()
    await act(async () => { await vi.advanceTimersByTimeAsync(EMPTY_FEED_POLL_MS) })
    expect(getArticles).toHaveBeenLastCalledWith(['Tech'], 'nonexistent')
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Clear search' })) })
    expect(input).toHaveValue('')
    expect(getArticles).toHaveBeenLastCalledWith(['Tech'], '')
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
    expect(getArticles).toHaveBeenLastCalledWith(['Tech'], 'new')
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
