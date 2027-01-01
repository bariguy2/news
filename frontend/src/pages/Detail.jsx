import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Link, useLocation, useParams } from 'react-router-dom'
import { activityId, startViewing } from '../activity.js'
import { getArticle, markArticleRead } from '../api.js'
import { formatRelativeTime } from '../time.js'
import SummaryContent from '../components/SummaryContent.jsx'
import TypingPreview from '../components/TypingPreview.jsx'
import ArticleTags from '../components/ArticleTags.jsx'
import ArticleBookmark from '../components/ArticleBookmark.jsx'
import useSavedArticles from '../useSavedArticles.js'
import OriginalSourceLink from '../components/OriginalSourceLink.jsx'
import CalendarFollowUp from '../components/CalendarFollowUp.jsx'

function SummarySections({ facts, impact }) {
  return <>
    <section className="facts-section" aria-labelledby="facts-title">
      <p className="section-label">Facts</p>
      <h2 id="facts-title">What happened</h2>
      {facts}
    </section>
    <aside className="impact-panel" aria-labelledby="impact-title">
      <p className="section-label">Analysis</p>
      <h2 id="impact-title">Why it matters</h2>
      {impact}
    </aside>
  </>
}


function Detail() {
  const savedArticles = useSavedArticles()
  const { id } = useParams()
  const location = useLocation()
  const view = useRef({})
  const [article, setArticle] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [readError, setReadError] = useState('')
  const [savingRead, setSavingRead] = useState(false)
  const [animateSummary, setAnimateSummary] = useState(false)
  const finishAnimation = useCallback(() => setAnimateSummary(false), [])
  const handleOriginalOpened = useCallback((articleId, timestamp) => {
    setArticle((previous) => previous?.id === articleId
      ? { ...previous, original_opened_at: timestamp } : previous)
  }, [])
  const currentId = useRef(id)
  currentId.current = id
  useEffect(() => {
    if (loading || error || !article?.summary_version_id || String(article.id) !== id) return
    const key = `${location.key}:${id}:${article.summary_version_id}`
    if (view.current.key !== key) view.current = { key, id: activityId() }
    if (!view.current.id) return
    return startViewing({ articleId: article.id, versionId: article.summary_version_id, viewId: view.current.id })
  }, [loading, error, id, article?.id, article?.summary_version_id, location.key])
  useLayoutEffect(() => { window.scrollTo({ top: 0, left: 0, behavior: 'instant' }) }, [id])
  async function retryRead() {
    setSavingRead(true)
    try {
      const result = await markArticleRead(id)
      if (currentId.current !== id) return
      setArticle((previous) => ({ ...previous, read_at: result.read_at }))
      setReadError('')
    } catch {
      if (currentId.current === id) setReadError('Could not save read status.')
    } finally {
      if (currentId.current === id) setSavingRead(false)
    }
  }

  useEffect(() => {
    let active = true
    setLoading(true)
    setError('')
    setReadError('')
    setSavingRead(false)
    setAnimateSummary(false)

    getArticle(id)
      .then((result) => {
        if (!active) return
        setArticle(result)
        // Keep the first-open decision separate from the read write below.
        setAnimateSummary(!result.read_at)
        if (!result.read_at) {
          markArticleRead(id).then((status) => {
            if (active) setArticle((previous) => ({ ...previous, read_at: status.read_at }))
          }).catch(() => {
            if (active) setReadError('Could not save read status.')
          })
        }
      })
      .catch(() => {
        if (active) setError('This summary is not available.')
      })
      .finally(() => {
        if (active) setLoading(false)
      })

    return () => {
      active = false
    }
  }, [id])

  if (loading) {
    return (
      <main className="status-page" aria-busy="true">
        <p className="eyebrow">Article summary</p>
        <h1>Loading story…</h1>
      </main>
    )
  }

  if (error || !article) {
    return (
      <main className="status-page">
        <p className="eyebrow">Article summary</p>
        <h1>Summary unavailable</h1>
        <p>{error}</p>
        <Link className="secondary-button inline-button" to="/feed">Back to your briefing</Link>
      </main>
    )
  }

  return (
    <main className="detail-page">
      <Link className="back-link" to="/feed"><span aria-hidden="true">←</span> Your briefing</Link>

      <article className="summary-article">
        <header className="detail-header story-card-bookmarkable">
          <div className="story-meta">
            <div className="detail-badges">
              <span className="category-badge">{article.category}</span>
              {article.read_at && <span className="read-badge">Summary read</span>}
              {article.original_opened_at && <span className="read-badge original-opened-badge">Original opened</span>}
            </div>
            <div className="detail-byline">
              <span>{article.source}</span>
              <span aria-hidden="true">·</span>
              <time dateTime={article.published_at ?? undefined}>{formatRelativeTime(article.published_at)}</time>
            </div>
          </div>
          <ArticleBookmark article={article} savedArticles={savedArticles} />
          {savedArticles.error && <p role="alert">{savedArticles.error}</p>}
          <ArticleTags tags={article.subcategory_tags} />
          <h1>{article.title}</h1>
          {readError && <div role="alert"><p>{readError}</p>
            <button type="button" className="secondary-button" disabled={savingRead} onClick={retryRead}>Retry saving read status</button>
          </div>}
        </header>

        {animateSummary ? <TypingPreview key={id} factsText={article.summary_facts}
          impactText={article.summary_impact} simultaneous onComplete={finishAnimation}>
          {(facts, impact) => <SummarySections facts={facts} impact={impact} />}
        </TypingPreview> : <SummarySections facts={<SummaryContent text={article.summary_facts} />}
          impact={<SummaryContent text={article.summary_impact} />} />}

        <OriginalSourceLink key={`original-${id}`} article={article} onSaved={handleOriginalOpened} className="source-link">
          <span>Read full article at {article.source}</span> <span aria-hidden="true">↗</span>
        </OriginalSourceLink>
        <CalendarFollowUp key={`follow-up-${id}`} article={article} />
      </article>
    </main>
  )
}


export default Detail
