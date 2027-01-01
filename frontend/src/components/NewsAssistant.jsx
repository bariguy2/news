import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { sendChat } from '../api.js'
import OriginalSourceLink from './OriginalSourceLink.jsx'
import ArticleProgress from './ArticleProgress.jsx'
import { directCommand, resolveSelection } from './assistantActions.js'
import './NewsAssistant.css'

function AssistantMark() {
  return <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M5 18H4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2h-9l-6 4z" />
    <path d="M7 9h10M7 13h6" />
  </svg>
}

function failureMessage(error) {
  if (error.dailyLimit) return 'The daily chat allowance is used up. Try again after midnight UTC.'
  if (error.status === 429) return 'Chat is busy. Wait a minute before trying again.'
  if (error.status === 503) return 'Chat is unavailable. Check the server’s chat configuration.'
  if (error.status === 404) return 'Chat is unavailable on this version of the server.'
  if (error.status === 422) return 'Please shorten your question and try again.'
  return 'No complete reply received. Your question is ready to resend.'
}

const labels = { save: 'Save', remove: 'Remove bookmark', summarize: 'Summarize' }

function ArticleResults({ articles, position, onOriginal, controls }) {
  return <ol className="assistant-results" start={position ?? 1}>
    {articles.map((article) => <li key={article.url}>
      <small>{article.source}{article.published_at && ` · ${article.published_at.slice(0, 10)} UTC`}</small>
      <strong>{article.title}</strong>
      <div>
        {/^https?:\/\//i.test(article.url) && (article.id ?
          <OriginalSourceLink article={article} onSaved={onOriginal}>Read original ↗</OriginalSourceLink>
          : <a href={article.url} target="_blank" rel="noopener noreferrer">Read original ↗</a>)}
      </div>
      {controls(article)}
    </li>)}
  </ol>
}

export default function NewsAssistant({ feed, selectedDay, onOriginal, onShowDay, bookmarks,
  requestSummary, requesting, onStatusChange }) {
  const [turns, setTurns] = useState([])
  const [draft, setDraft] = useState('')
  const [pending, setPending] = useState('')
  const [error, setError] = useState('')
  const [review, setReview] = useState(null)
  const [statuses, setStatuses] = useState({})
  const [working, setWorking] = useState(false)
  const busy = useRef(false)
  const mounted = useRef(false)
  const request = useRef(null)
  const input = useRef(null)
  const thread = useRef(null)
  const panel = useRef(null)

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false; request.current?.abort() }
  }, [])
  useEffect(() => {
    const log = thread.current
    if (pending || error || review || working) log.scrollTop = log.scrollHeight
    else if (turns.length) {
      log.scrollTop += log.lastElementChild.getBoundingClientRect().top - log.getBoundingClientRect().top - 16
    }
  }, [pending, turns, error, review, working])

  const finishSummary = useCallback((id, status) => {
    setStatuses(previous => ({ ...previous, [id]: status }))
    onStatusChange(id, status)
  }, [onStatusChange])

  function statusOf(article) {
    const current = feed.find(item => item.id === article.id)?.summary_status
    if ([current, statuses[article.id], article.summary_status].includes('done')) return 'done'
    if (current === 'pending' || current === 'failed') return current
    return statuses[article.id] ?? current ?? article.summary_status
  }

  function append(turn) {
    setTurns(previous => [...previous, turn].slice(-30))
  }

  async function execute({ operation, articles, question, position }) {
    if (busy.current) return
    busy.current = true
    setWorking(true)
    setReview(null)
    setError('')
    try {
      const outcomes = []
      for (const article of articles) {
        if (!mounted.current) return
        if (operation === 'summarize') {
          const current = statusOf(article)
          const status = ['done', 'pending'].includes(current) ? current : await requestSummary(article)
          if (status) setStatuses(previous => ({ ...previous, [article.id]: status }))
          outcomes.push(status === 'done' ? 'Summary ready' : status === 'pending' ? 'Summary requested' : 'Summary request failed')
        } else {
          const save = operation === 'save'
          const ok = await bookmarks.setSaved(article, save)
          outcomes.push(ok ? (save ? 'Saved' : 'Bookmark removed') : 'Could not update bookmark')
        }
      }
      if (mounted.current) append({ question, articles, position: position ?? 1,
        answer: outcomes.length === 1 ? outcomes[0] : outcomes.map((outcome, i) => `${i + 1}. ${outcome}`).join('\n') })
    } finally {
      busy.current = false
      setWorking(false)
    }
  }

  function propose(action, question, direct) {
    if (action.kind === 'saved') {
      if (bookmarks.loading || bookmarks.error) {
        setDraft(current => current || question)
        setError(bookmarks.error || 'Loading saved articles. Try again shortly.')
        return
      }
      const articles = bookmarks.articles.slice(0, 5).map(item => feed.find(card => card.url === item.url) ?? item)
      append({ question, articles, savedList: true,
        answer: articles.length ? `Your latest saved articles (${articles.length})` : 'No saved articles yet.' })
      return
    }
    const articles = resolveSelection(action, turns, feed, bookmarks.articles)
    if (!articles.length) {
      append({ question, answer: 'Which article do you mean? Choose a numbered result or use its action buttons.' })
      return
    }
    if (action.operation === 'remove' && articles.some(item => !bookmarks.articles.some(saved => saved.url === item.url))) {
      append({ question, answer: 'I couldn’t find every selected story in Saved Articles. No bookmarks changed.' })
      return
    }
    if (action.operation === 'summarize' && articles.some(item => !item.id)) {
      append({ question, answer: 'I can’t match that bookmark to an available article. Search for its headline first.' })
      return
    }
    const position = action.target === 'last' ? turns.findLast(turn => turn.articles)?.position : action.positions[0]
    const plan = { operation: action.operation, articles, question, position: articles.length === 1 ? position : 1 }
    if (direct && articles.length === 1 && action.operation !== 'remove') return execute(plan)
    setReview(plan)
  }

  async function submit(suggestion) {
    const question = suggestion ?? draft.trim()
    if (!question || request.current || busy.current || review) return
    if (!suggestion) setDraft('')
    setError('')
    const command = directCommand(question)
    if (command) {
      return propose(command, question, true)
    }
    const controller = new AbortController()
    request.current = controller
    setPending(question)
    try {
      const { reply, articles, reference, search, proposal } = await sendChat(question, turns, controller.signal, selectedDay)
      if (controller.signal.aborted) return
      if (typeof reply !== 'string' || !reply.trim()) throw new Error()
      if (proposal) return propose(proposal, question, false)
      const turn = { question, answer: reply, articles, search }
      if (reference) {
        // Resolve against the order the reader saw at send time, never a model-generated ID.
        const previous = turns.findLast((item) => item.articles && !item.position)
        const list = reference.target === 'feed' ? feed : previous?.articles ?? feed
        const article = list[reference.position - 1]
        if (article) {
          turn.articles = [article]
          turn.position = reference.position
        } else {
          turn.answer = 'I can’t find that number in the list. Which story did you mean?'
        }
      }
      append(turn)
    } catch (reason) {
      if (!controller.signal.aborted) {
        setDraft(current => current || question)
        setError(failureMessage(reason))
      }
    } finally {
      request.current = null
      if (!controller.signal.aborted) setPending('')
    }
  }

  const blocked = Boolean(pending || working || review)
  function controls(article, index) {
    const saved = bookmarks.articles.some(item => item.url === article.url)
    const status = statusOf(article)
    const latest = turns.findLastIndex(turn => turn.articles?.some(item => item.url === article.url)) === index
    function select(operation) {
      const turn = turns[index]
      const position = (turn.position ?? 1) + turn.articles.indexOf(article)
      const plan = { operation, articles: [article], question: labels[operation], position }
      if (operation === 'remove') setReview(plan)
      else execute(plan)
    }
    return <>
      <div className="assistant-actions">
        <button type="button" disabled={blocked || bookmarks.loading || bookmarks.pending[article.url]}
          onClick={() => select(saved ? 'remove' : 'save')}>{saved ? 'Remove bookmark' : 'Save'}</button>
        {article.id && (status === 'done' ? <Link to={`/article/${article.id}`}>Open summary</Link>
          : status === 'pending' ? <span>Summary pending</span>
            : <button type="button" disabled={blocked || requesting[article.id]}
              onClick={() => select('summarize')}>{status === 'failed' ? 'Retry summary' : 'Summarize'}</button>)}
      </div>
      {latest && status === 'pending' && !feed.some(item => item.id === article.id && item.summary_status === 'pending') &&
        <ArticleProgress article={{ ...article, summary_status: status }} onStatusChange={finishSummary} />}
    </>
  }

  return <>
    <button type="button" className="assistant-launch" popoverTarget="news-assistant"
      aria-label="News assistant" title="News assistant">
      <AssistantMark /><span>Assistant</span>
    </button>
    <aside ref={panel} id="news-assistant" popover="auto" aria-labelledby="assistant-title" className="news-assistant">
      <header>
        <AssistantMark />
        <strong id="assistant-title">News assistant</strong>
        <button type="button" popoverTarget="news-assistant" popoverTargetAction="hide"
          aria-label="Close assistant">×</button>
      </header>
      <div className="assistant-thread" ref={thread} tabIndex={0} role="log" aria-label="Conversation">
        {!turns.length && !pending && <>
          <p className="assistant-divider">Start a conversation</p>
          <p className="eyebrow">Ask about the news</p>
          <p>Search your briefing by topic, publisher or date. Try “Save the second one”
            or “Summarize it” after a search.</p>
          <p className="assistant-suggestions">Try a question</p>
          {['Show me today’s unread stories', 'Find recent AI news', 'Show my saved articles', 'How do I find older articles?'].map((text) =>
            <button type="button" key={text} disabled={blocked} onClick={() => submit(text)}>{text}</button>)}
        </>}
        {turns.map(({ question, answer, articles, position, search, savedList }, index) => <div key={index}>
          <p className="assistant-question">{question}</p>
          <p className="eyebrow">Assistant</p>
          <p className="assistant-answer">{answer}</p>
          {articles?.length > 0 && <ArticleResults articles={articles} position={position} onOriginal={onOriginal}
            controls={article => controls(article, index)} />}
          {savedList && <Link to="/profile">View all saved articles</Link>}
          {search?.day && <button type="button" className="assistant-day" onClick={() => {
            panel.current.hidePopover()
            onShowDay(search)
          }}>{search.category ? 'View day across my categories' : 'View day in calendar'}</button>}
        </div>)}
        {pending && <><p className="assistant-question">{pending}</p><p role="status">Thinking…</p></>}
        {working && <p role="status">Updating articles…</p>}
        {review && <section className="assistant-review" aria-label="Review article action">
          <strong>{labels[review.operation]}?</strong>
          <ol>{review.articles.map(item => <li key={item.url}>{item.title} · {item.source}</li>)}</ol>
          <div className="assistant-actions">
            <button type="button" onClick={() => execute(review)}>Confirm</button>
            <button type="button" onClick={() => { setReview(null); input.current.focus() }}>Cancel</button>
          </div>
        </section>}
        {error && <p role="alert">{error}</p>}
      </div>
      <footer>
        <form className="assistant-composer" onSubmit={event => { event.preventDefault(); submit() }}>
          <input ref={input} aria-label="Message the assistant" placeholder="Ask about the news…"
            value={draft} maxLength={2000} autoComplete="off" readOnly={blocked}
            onChange={(event) => setDraft(event.target.value)} />
          <button type="submit" disabled={!draft.trim() || blocked} aria-label="Send message">↑</button>
        </form>
        <small>Don’t share sensitive data. Chat clears when you leave the briefing.</small>
      </footer>
    </aside>
  </>
}
