import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { getArticles, getCollectionStatus, getPreferences, getPublishers, requestSummary } from '../api.js'
import { formatRelativeTime } from '../time.js'
import ArticleProgress from '../components/ArticleProgress.jsx'
import ArticleBookmark from '../components/ArticleBookmark.jsx'
import ArticleTags from '../components/ArticleTags.jsx'
import ArticleCalendar, { formatPublicationDay } from '../components/ArticleCalendar.jsx'
import OriginalSourceLink from '../components/OriginalSourceLink.jsx'
import NewsLoading from '../components/NewsLoading.jsx'
import ProfileDropdown from '../components/ProfileDropdown.jsx'
import NewsAssistant from '../components/NewsAssistant.jsx'
import useStableFeedScroll from '../useStableFeedScroll.js'
import useSavedArticles from '../useSavedArticles.js'


export const EMPTY_FEED_POLL_MS = 5_000
export const POPULATED_FEED_POLL_MS = 15_000
const INTEREST_LIST = new Intl.ListFormat('en', { style: 'long', type: 'conjunction' })
const DEFAULT_FILTERS = { publisher: '', publishedOn: '', sort: 'briefing' }


function StoryCardContent({ article }) {
  return (
    <>
      <div className="story-meta">
        <span className="category-badge">{article.category}</span>
        {article.summary_status === 'done' && article.read_at && <span className="read-badge">Summary read</span>}
        {article.original_opened_at && <span className="read-badge original-opened-badge">Original opened</span>}
        <span>{article.source}</span>
        <span aria-hidden="true">·</span>
        <time dateTime={article.published_at ?? undefined}>{formatRelativeTime(article.published_at)}</time>
      </div>
      <ArticleTags tags={article.subcategory_tags} />
      <h2>{article.title}</h2>
    </>
  )
}


function Feed({ savedView, user }) {
  const localView = useRef({ search: '', position: null })
  const view = savedView ?? localView
  const [articles, setArticles] = useState([])
  const savedArticles = useSavedArticles()
  const [search, setSearch] = useState(view.current.search)
  const [query, setQuery] = useState(() => view.current.search.trim())
  const [filters, setFilters] = useState(() => view.current.filters ?? DEFAULT_FILTERS)
  const [draftFilters, setDraftFilters] = useState(() => {
    const { reading, limit, ...draft } = filters
    return draft
  })
  const [calendarOpen, setCalendarOpen] = useState(() => Boolean(view.current.calendarOpen))
  const [dateMode, setDateMode] = useState(() => {
    if (filters.publishedFrom && filters.publishedTo) return 'range'
    if (filters.publishedFrom) return 'from'
    if (filters.publishedTo) return 'to'
    return 'on'
  })
  const [publishers, setPublishers] = useState(null)
  const [publisherError, setPublisherError] = useState(false)
  const [publisherReload, setPublisherReload] = useState(0)
  const hasFilters = Boolean(filters.publisher || filters.publishedOn || filters.publishedFrom || filters.publishedTo)
  const narrowing = Boolean(query || hasFilters)
  const [categories, setCategories] = useState([])
  const [focusedInterests, setFocusedInterests] = useState([])
  const hasDetailedInterests = focusedInterests.length > 0
  const emptyInterestMessage = focusedInterests.length === 1
    ? `No ${focusedInterests[0]} stories found yet.`
    : `No stories found yet for ${INTEREST_LIST.format(focusedInterests)}.`
  const [loading, setLoading] = useState(true)
  const [collectionStatus, setCollectionStatus] = useState('idle')
  const [error, setError] = useState('')
  const [reloadKey, setReloadKey] = useState(0)
  const [requesting, setRequesting] = useState({})
  const summaryRequests = useRef(new Set())
  const [requestErrors, setRequestErrors] = useState({})
  const refreshArticles = useRef(() => {})
  const [checkingArchive, setCheckingArchive] = useState(false)
  const [refreshingArchive, setRefreshingArchive] = useState(false)
  const pendingDay = loading || checkingArchive || refreshingArchive
  const [calendarRevision, setCalendarRevision] = useState(0)
  const [progress, setProgress] = useState(null)
  const daily = progress?.[filters.publishedOn]
  const totals = daily && { all: daily.total, read: daily.read, unread: daily.total - daily.read }
  const refreshAfterArchive = useCallback(() => {
    setRefreshingArchive(true)
    setCalendarRevision((value) => value + 1)
    setPublisherReload((value) => value + 1)
    refreshArticles.current()
  }, [])
  const summaryUpdates = useRef({ revision: 0, articles: {} })
  const originalOpens = useRef(new Map())
  const listRef = useRef(null)
  const returnPosition = useRef(view.current.position)
  const positionRestored = useRef(false)
  const openedArticle = useRef(false)
  const latestSearch = useRef(search)
  latestSearch.current = search

  useLayoutEffect(() => () => {
    view.current.search = latestSearch.current
    if (openedArticle.current || !listRef.current) return
    const visible = [...listRef.current.querySelectorAll('[data-article-id]')]
      .find((card) => card.getBoundingClientRect().bottom > 0)
    if (visible) view.current.position = { articleId: visible.dataset.articleId,
      offset: visible.getBoundingClientRect().top, scrollY: window.scrollY }
  }, [view])

  useLayoutEffect(() => {
    if (loading || error || positionRestored.current) return
    positionRestored.current = true
    const position = returnPosition.current
    const anchor = position && [...(listRef.current?.querySelectorAll('[data-article-id]') ?? [])]
      .find((card) => card.dataset.articleId === position.articleId)
    const top = anchor ? window.scrollY + anchor.getBoundingClientRect().top - position.offset
      : position?.scrollY ?? 0
    window.scrollTo({ top: Math.max(0, top), left: 0, behavior: 'instant' })
    anchor?.focus({ preventScroll: true })
  }, [loading, error])

  useStableFeedScroll(listRef, !loading && !error && articles.length > 0, query)

  function resetReadingPosition() {
    positionRestored.current = true
    returnPosition.current = null
    view.current.position = null
    openedArticle.current = false
  }

  function changeSearch(value) {
    resetReadingPosition()
    setSearch(value)
  }

  function applyFilters(next, draft = next) {
    resetReadingPosition()
    view.current.filters = next
    setFilters(next)
    setDraftFilters(draft)
  }

  function selectCalendarDate(publishedOn) {
    const withDate = ({ publisher, sort }) => ({ publisher, sort, publishedOn })
    setDateMode('on')
    const reading = publishedOn && filters.reading ? { reading: filters.reading } : {}
    applyFilters({ ...withDate(filters), ...reading }, withDate(draftFilters))
  }

  function toggleCalendar(open) {
    view.current.calendarOpen = open
    setCalendarOpen(open)
  }

  function showAssistantDay({ day, query, publisher, sort, reading }) {
    changeSearch(query)
    setQuery(query)
    setDateMode('on')
    toggleCalendar(true)
    const next = { publishedOn: day, publisher, sort }
    applyFilters(reading === 'all' ? next : { ...next, reading }, next)
    document.querySelector('.article-calendar > summary')?.focus()
  }

  function rememberArticle(event, articleId) {
    if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
    openedArticle.current = true
    view.current.search = search
    view.current.position = { articleId: String(articleId),
      offset: event.currentTarget.getBoundingClientRect().top, scrollY: window.scrollY }
  }

  const handleSummaryStatus = useCallback((articleId, status) => {
    if (status !== 'done' && status !== 'failed') return
    const updates = summaryUpdates.current
    updates.articles[articleId] = { status, revision: ++updates.revision }
    setArticles((previous) => previous.map((item) => item.id === articleId && item.summary_status === 'pending'
      ? { ...item, summary_status: status } : item))
    refreshArticles.current()
  }, [])

  const handleOriginalOpened = useCallback((articleId, timestamp) => {
    originalOpens.current.set(articleId, timestamp)
    setCalendarRevision((value) => value + 1)
    if (filters.reading === 'unread') refreshArticles.current()
    setArticles((previous) => filters.reading === 'unread'
      ? previous.filter((item) => item.id !== articleId)
      : previous.map((item) => item.id === articleId ? { ...item, original_opened_at: timestamp } : item))
  }, [filters.reading])

  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(search.trim()), 300)
    return () => window.clearTimeout(timer)
  }, [search])

  useEffect(() => {
    let active = true
    setPublisherError(false)
    getPublishers()
      .then((names) => { if (active) setPublishers(names) })
      .catch(() => {
        if (active) {
          setPublishers(null)
          setPublisherError(true)
        }
      })
    return () => { active = false }
  }, [publisherReload])

  async function summarizeArticle(article) {
    if (summaryRequests.current.has(article.id)) return
    summaryRequests.current.add(article.id)
    setRequesting((previous) => ({ ...previous, [article.id]: true }))
    setRequestErrors((previous) => ({ ...previous, [article.id]: '' }))
    try {
      const result = await requestSummary(article.id)
      const updates = summaryUpdates.current
      updates.articles[article.id] = { status: result.summary_status, revision: ++updates.revision }
      setArticles((previous) => previous.map((item) => item.id === article.id
        ? { ...item, summary_status: result.summary_status } : item))
      refreshArticles.current()
      return result.summary_status
    } catch {
      setRequestErrors((previous) => ({ ...previous, [article.id]: 'Could not request a summary. Please try again.' }))
    } finally {
      summaryRequests.current.delete(article.id)
      setRequesting((previous) => ({ ...previous, [article.id]: false }))
    }
  }

  useEffect(() => {
    let active = true
    let pollTimer = null
    let hasPendingArticles = true
    let loadInProgress = false
    let refreshQueued = false
    let hasArticles = false
    let needsInitialLoad = true
    setRefreshingArchive(false)
    setLoading(true)
    setCollectionStatus('idle')
    setError('')

    function schedulePoll(selectedCategories) {
      if (!active || document.hidden) return
      window.clearTimeout(pollTimer)
      const delay = hasPendingArticles ? EMPTY_FEED_POLL_MS : POPULATED_FEED_POLL_MS
      pollTimer = window.setTimeout(
        () => loadArticles(selectedCategories),
        delay,
      )
    }

    async function loadArticles(selectedCategories) {
      if (!active || document.hidden) return
      if (loadInProgress) {
        refreshQueued = true
        return
      }
      loadInProgress = true
      const initialLoad = needsInitialLoad
      const requestRevision = summaryUpdates.current.revision
      try {
        const result = await getArticles(selectedCategories, query, filters)
        if (!active) return
        let status = 'idle'
        if (result.length === 0 && !narrowing && !document.hidden) {
          try {
            status = (await getCollectionStatus()).status
          } catch {
            status = 'unavailable'
          }
          if (!active) return
        }
        setCollectionStatus(status)
        hasArticles = result.length > 0
        const resolved = result.map((item) => {
          const update = summaryUpdates.current.articles[item.id]
          return { ...item,
            original_opened_at: item.original_opened_at ?? originalOpens.current.get(item.id) ?? null,
            ...(item.summary_status !== 'done' && update?.revision > requestRevision
              ? { summary_status: update.status } : {}),
          }
        })
        hasPendingArticles = (!filters.publishedOn && resolved.length === 0) || resolved.some((article) => article.summary_status === 'pending')
        setArticles((previous) => {
          const visible = filters.reading === 'unread'
            ? resolved.filter((item) => !item.read_at && !item.original_opened_at) : resolved
          if (initialLoad) return visible
          // Refresh each card in place during this visit. A new visit or search
          // adopts the API's summarized-first order; new arrivals append here.
          const incoming = new Map(visible.map((article) => [article.id, article]))
          const retained = previous.flatMap((article) => {
            const updated = incoming.get(article.id)
            incoming.delete(article.id)
            return updated ? [updated] : []
          })
          return [...retained, ...incoming.values()]
        })
        setError('')
      } catch {
        if (active && (initialLoad || !hasArticles)) {
          setError('Your briefing could not be loaded.')
        }
      } finally {
        loadInProgress = false
        if (active) {
          if (initialLoad) {
            needsInitialLoad = false
            setLoading(false)
          }
          if (refreshQueued) {
            refreshQueued = false
            loadArticles(selectedCategories)
          } else {
            setRefreshingArchive(false)
            schedulePoll(selectedCategories)
          }
        }
      }
    }

    async function loadFeed() {
      try {
        const preferences = await getPreferences()
        if (!active) return
        setCategories(preferences.selected_categories)
        setFocusedInterests([...new Set(Object.values(preferences.focused_interests ?? {}).flatMap((interest) =>
          (interest.topics ?? []).flatMap((topic) => interest.teams?.[topic]?.length ? interest.teams[topic] : [topic])))])
        refreshArticles.current = () => {
          if (pollTimer !== null) window.clearTimeout(pollTimer)
          loadArticles(preferences.selected_categories)
        }
        await loadArticles(preferences.selected_categories)
      } catch {
        if (active) {
          setRefreshingArchive(false)
          setError('Your briefing could not be loaded.')
          setLoading(false)
        }
      }
    }

    function handleVisibilityChange() {
      window.clearTimeout(pollTimer)
      if (document.hidden) {
        refreshQueued = false
      } else {
        refreshArticles.current()
      }
    }

    document.addEventListener('visibilitychange', handleVisibilityChange)
    loadFeed()

    return () => {
      active = false
      refreshArticles.current = () => {}
      document.removeEventListener('visibilitychange', handleVisibilityChange)
      if (pollTimer !== null) window.clearTimeout(pollTimer)
    }
  }, [reloadKey, query, filters, narrowing])

  return (
    <main className="feed-page">
      <header className="feed-header">
        <div className="feed-heading">
          <div>
            <p className="eyebrow">Local news</p>
            <h1>Your briefing</h1>
          </div>
          <div className="briefing-tools">
            <NewsAssistant feed={loading || error ? [] : articles} selectedDay={filters.publishedOn}
              bookmarks={savedArticles} requestSummary={summarizeArticle} requesting={requesting}
              onStatusChange={handleSummaryStatus}
              onOriginal={handleOriginalOpened} onShowDay={showAssistantDay} />
            <ProfileDropdown user={user} />
          </div>
        </div>
        <p className="lede">Choose a story to summarize. Ready summaries are saved for everyone to read.</p>
        {categories.length > 0 && (
          <div className="active-categories" aria-label="Selected categories">
            {categories.map((category) => <span key={category}>{category}</span>)}
          </div>
        )}
      </header>


      <div className="feed-search" role="search" aria-label="Article search">
        <label htmlFor="article-search">Search articles</label>
        <div className="search-controls">
          <input id="article-search" type="search" maxLength={200}
            placeholder="Search by keyword…" value={search}
            aria-describedby="search-help"
            onChange={(event) => changeSearch(event.target.value)} />
          {search && <button type="button" className="secondary-button"
            onClick={() => { changeSearch(''); setQuery('') }}>Clear search</button>}
        </div>
        <p id="search-help">Search fetched stories in your selected categories, including available AI summaries.</p>
      </div>

      <details className="feed-filters"
        open={Boolean(filters.publisher || filters.sort !== 'briefing' || (hasFilters && !calendarOpen)) || undefined}
        onToggle={(event) => { if (event.currentTarget.open) setPublisherReload((value) => value + 1) }}>
        <summary>Filter and sort articles{(hasFilters || filters.sort !== 'briefing') && ' (active)'}</summary>
        <form className="feed-filter-form" onSubmit={(event) => {
          event.preventDefault()
          applyFilters(draftFilters)
        }}>
          <label>Publishers
            <select className={draftFilters.publisher ? undefined : 'filter-placeholder'} value={draftFilters.publisher} disabled={!publishers?.length}
              onChange={(event) => setDraftFilters({ ...draftFilters, publisher: event.target.value })}>
              <option value="" disabled hidden>{publisherError ? 'Publishers unavailable' : publishers === null ? 'Loading publishers…' : publishers.length ? 'All Publishers' : 'No matching publishers'}</option>
              {draftFilters.publisher && !publishers?.includes(draftFilters.publisher)
                && <option value={draftFilters.publisher} disabled>{draftFilters.publisher} (no matches)</option>}
              {publishers?.map((publisher) => <option key={publisher} value={publisher}>{publisher}</option>)}
            </select>
          </label>
          <label>Published date (UTC)
            <select value={dateMode} onChange={(event) => {
              setDateMode(event.target.value)
              const { publisher, sort } = draftFilters
              setDraftFilters({ ...DEFAULT_FILTERS, publisher, sort })
            }}>
              <option value="on">On a specific date</option>
              <option value="range">Between two dates</option>
              <option value="from">On or after a date</option>
              <option value="to">On or before a date</option>
            </select>
          </label>
          {dateMode === 'on' && <label>Exact date
            <input type="date" value={draftFilters.publishedOn}
              onChange={(event) => setDraftFilters({ ...draftFilters, publishedOn: event.target.value })} />
          </label>}
          {(dateMode === 'range' || dateMode === 'from') && <label>Start date
            <input type="date" required value={draftFilters.publishedFrom ?? ''}
              max={dateMode === 'range' ? draftFilters.publishedTo || undefined : undefined}
              onChange={(event) => setDraftFilters({ ...draftFilters, publishedFrom: event.target.value })} />
          </label>}
          {(dateMode === 'range' || dateMode === 'to') && <label>End date
            <input type="date" required value={draftFilters.publishedTo ?? ''}
              min={dateMode === 'range' ? draftFilters.publishedFrom || undefined : undefined}
              onChange={(event) => setDraftFilters({ ...draftFilters, publishedTo: event.target.value })} />
          </label>}
          <label>Sort by
            <select className={draftFilters.sort === 'briefing' ? 'filter-placeholder' : undefined} value={draftFilters.sort}
              onChange={(event) => setDraftFilters({ ...draftFilters, sort: event.target.value })}>
              <option value="briefing" disabled hidden>Sort By</option>
              <option value="recent">Newest published first</option>
              <option value="oldest">Oldest published first</option>
            </select>
          </label>
          <div className="feed-filter-actions">
            <button type="submit" className="primary-button">Apply filters</button>
            <button type="button" className="secondary-button" onClick={() => {
              setDateMode('on')
              applyFilters(DEFAULT_FILTERS)
            }}>Clear filters</button>
          </div>
        </form>
      </details>

      <ArticleCalendar selectedDay={filters.publishedOn ?? ''}
        hasDateRange={Boolean(filters.publishedFrom || filters.publishedTo)} open={calendarOpen}
        publisher={filters.publisher}
        hasArticles={pendingDay || error || filters.reading ? null : articles.length > 0}
        query={query} revision={calendarRevision} onProgress={setProgress} onChecking={setCheckingArchive}
        onArchiveRefresh={refreshAfterArchive}
        onToggle={toggleCalendar} onSelect={selectCalendarDate} />

      {filters.publishedOn && (
        <div className="reading-filters" role="group" aria-label="Reading status">
          {['all', 'unread', 'read'].map((mode) => {
            const count = totals?.[mode]
            return <button key={mode} type="button" aria-pressed={(filters.reading ?? 'all') === mode}
              onClick={() => {
                const { reading, limit, ...base } = filters
                applyFilters(mode === 'all' ? base : { ...base, reading: mode }, draftFilters)
              }}>
              {mode[0].toUpperCase() + mode.slice(1)}{count != null && ` (${count})`}
            </button>
          })}
        </div>
      )}
      {pendingDay && !error && <NewsLoading
        dateLabel={filters.publishedOn && formatPublicationDay(filters.publishedOn)}
        showPreview={loading || articles.length === 0} />}
      {!pendingDay && !error && articles.length === 0 && !narrowing && collectionStatus === 'fetching'
        && <NewsLoading collecting />}

      {!loading && error && (
        <div className="error-panel" role="alert">
          <p>{error}</p>
          <button type="button" className="secondary-button" onClick={() => setReloadKey((key) => key + 1)}>
            Try again
          </button>
        </div>
      )}

      {!pendingDay && !error && articles.length === 0 && (narrowing || collectionStatus !== 'fetching') && (
        <section className="empty-state">
          <h2>{narrowing ? 'No matching stories' : hasDetailedInterests && collectionStatus === 'idle' ? 'News sources checked.' : 'No stories yet'}</h2>
          <p>{filters.reading ? `No ${filters.reading} stories for this date. Select All to see every match.`
            : filters.publishedOn ? `No available articles match your briefing on ${formatPublicationDay(filters.publishedOn)} (UTC). Choose another day or select All dates.`
            : hasFilters ? 'Try a different publisher or date, or clear your filters.' : query ? 'Try another keyword or clear your search.'
            : hasDetailedInterests ? emptyInterestMessage
            : 'No recent stories are available yet. We’ll keep checking for new headlines automatically.'}</p>
          {!narrowing && hasDetailedInterests && collectionStatus === 'idle'
            && <p>New matching stories will appear here automatically.</p>}
          {!narrowing && collectionStatus === 'unavailable'
            && <p>We couldn’t confirm whether news sources are updating. We’ll keep checking automatically.</p>}
        </section>
      )}

      {savedArticles.error && <p role="alert">{savedArticles.error}</p>}
      {!loading && !error && articles.length > 0 && (
        <section className="story-list" aria-label="Headlines" ref={listRef}>
          {articles.map((article) => article.summary_status !== 'done' ? (
            <article className="story-card story-card-pending story-card-bookmarkable" key={article.id} data-article-id={article.id}>
              <StoryCardContent article={article} />
              <ArticleBookmark article={article} savedArticles={savedArticles} />
              <p className="summary-pending" aria-live="polite">
                {article.summary_status === 'pending' ? 'Summary in progress'
                  : article.summary_status === 'failed' ? 'Summary could not be completed'
                    : 'Would you like an AI summary?'}
              </p>
              <ArticleProgress article={article} onStatusChange={handleSummaryStatus} />
              <div className="story-card-actions">
                {article.summary_status !== 'pending' && (
                  <button
                    type="button"
                    className="secondary-button summary-button"
                    disabled={Boolean(requesting[article.id])}
                    aria-label={`${article.summary_status === 'failed' ? 'Retry summary' : 'Summarize'}: ${article.title}`}
                    onClick={() => summarizeArticle(article)}
                  >
                    {requesting[article.id] ? 'Requesting…' : article.summary_status === 'failed' ? 'Retry summary' : 'Summarize'}
                  </button>
                )}
                <OriginalSourceLink key={article.id} article={article} onSaved={handleOriginalOpened} className="story-original-link"
                  aria-label={`Read original at ${article.source}`}>
                  Read original<span className="story-original-provider"> at {article.source}</span> <span aria-hidden="true">↗</span>
                </OriginalSourceLink>
              </div>
              {requestErrors[article.id] && <p role="alert">{requestErrors[article.id]}</p>}
            </article>
          ) : (
            <article className="story-card story-card-bookmarkable" key={article.id}>
              <Link
                aria-label={`Open summary: ${article.title}`}
                className={`story-summary-link${article.read_at ? ' story-card-read' : ''}`}
                to={`/article/${article.id}`}
                data-article-id={article.id}
                onClick={(event) => rememberArticle(event, article.id)}
              >
                <StoryCardContent article={article} />
                <div className="story-card-footer">
                  <ArticleProgress article={article} onStatusChange={handleSummaryStatus} />
                  <span className="story-action">Open summary <span aria-hidden="true">→</span></span>
                </div>
              </Link>
              <ArticleBookmark article={article} savedArticles={savedArticles} />
            </article>
          ))}
        </section>
      )}
      {!loading && !error && filters.publishedOn && articles.length >= (filters.limit ?? 50)
        && (!totals || totals[filters.reading ?? 'all'] > articles.length) && (
        <button type="button" className="secondary-button" onClick={() => {
          const next = { ...filters, limit: (filters.limit ?? 50) + 50 }
          view.current.filters = next
          setFilters(next)
        }}>Show more articles</button>
      )}
    </main>
  )
}


export default Feed
