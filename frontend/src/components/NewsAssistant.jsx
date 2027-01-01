import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { sendChat } from '../api.js'
import OriginalSourceLink from './OriginalSourceLink.jsx'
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

function ArticleResults({ articles, position, onOriginal }) {
  return <ol className="assistant-results" start={position ?? 1}>
    {articles.map((article) => <li key={article.id}>
      <small>{article.source}{article.published_at && ` · ${article.published_at.slice(0, 10)} UTC`}</small>
      <strong>{article.title}</strong>
      <div>
        {article.summary_status === 'done' &&
          <Link to={`/article/${article.id}`}>Open summary</Link>}
        {/^https?:\/\//i.test(article.url) &&
          <OriginalSourceLink article={article} onSaved={onOriginal}>Read original ↗</OriginalSourceLink>}
      </div>
    </li>)}
  </ol>
}

export default function NewsAssistant({ feed, selectedDay, onOriginal, onShowDay }) {
  const [turns, setTurns] = useState([])
  const [draft, setDraft] = useState('')
  const [pending, setPending] = useState('')
  const [error, setError] = useState('')
  const request = useRef(null)
  const input = useRef(null)
  const thread = useRef(null)
  const panel = useRef(null)

  useEffect(() => () => request.current?.abort(), [])
  useEffect(() => {
    const log = thread.current
    if (pending || error) log.scrollTop = log.scrollHeight
    else if (turns.length) {
      log.scrollTop += log.lastElementChild.getBoundingClientRect().top - log.getBoundingClientRect().top - 16
    }
  }, [pending, turns, error])

  async function submit(event) {
    event.preventDefault()
    const question = draft.trim()
    if (!question || request.current) return
    const controller = new AbortController()
    request.current = controller
    setPending(question)
    setDraft('')
    setError('')
    try {
      const { reply, articles, reference, search } = await sendChat(question, turns, controller.signal, selectedDay)
      if (controller.signal.aborted) return
      if (typeof reply !== 'string' || !reply.trim()) throw new Error()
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
      setTurns([...turns, turn].slice(-30))
    } catch (reason) {
      if (!controller.signal.aborted) {
        setDraft(question)
        setError(failureMessage(reason))
      }
    } finally {
      request.current = null
      if (!controller.signal.aborted) setPending('')
    }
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
          <p>Search your briefing by topic, publisher or date. Ask for a story by number
            or narrow the results with a follow-up.</p>
          <p className="assistant-suggestions">Try a question</p>
          {['Show me today’s unread stories', 'Find recent AI news', 'How do I find older articles?'].map((text) =>
            <button type="button" key={text} onClick={() => { setDraft(text); input.current.focus() }}>{text}</button>)}
        </>}
        {turns.map(({ question, answer, articles, position, search }, index) => <div key={index}>
          <p className="assistant-question">{question}</p>
          <p className="eyebrow">Assistant</p>
          <p className="assistant-answer">{answer}</p>
          {articles?.length > 0 && <ArticleResults articles={articles} position={position} onOriginal={onOriginal} />}
          {search?.day && <button type="button" className="assistant-day" onClick={() => {
            panel.current.hidePopover()
            onShowDay(search)
          }}>{search.category ? 'View day across my categories' : 'View day in calendar'}</button>}
        </div>)}
        {pending && <><p className="assistant-question">{pending}</p><p role="status">Thinking…</p></>}
        {error && <p role="alert">{error}</p>}
      </div>
      <footer>
        <form className="assistant-composer" onSubmit={submit}>
          <input ref={input} aria-label="Message the assistant" placeholder="Ask about the news…"
            value={draft} maxLength={2000} autoComplete="off" readOnly={Boolean(pending)}
            onChange={(event) => setDraft(event.target.value)} />
          <button type="submit" disabled={!draft.trim() || Boolean(pending)} aria-label="Send message">↑</button>
        </form>
        <small>Don’t share sensitive data. Chat clears when you leave the briefing.</small>
      </footer>
    </aside>
  </>
}
