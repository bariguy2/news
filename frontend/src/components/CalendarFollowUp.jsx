import { createContext, useContext, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { authorize, clientId, draftUrl, followUp, identify, schedule } from '../calendar.js'

const Calendar = createContext({})

export function CalendarProvider({ reader, children }) {
  const [connection, setConnection] = useState(null)
  useEffect(() => {
    if (!connection) return
    const timer = setTimeout(() => setConnection(null), connection.expires - Date.now())
    return () => clearTimeout(timer)
  }, [connection])
  return <Calendar.Provider value={{ reader, connection, setConnection }}>{children}</Calendar.Provider>
}

export function ConnectedServices() {
  const { reader, connection, setConnection } = useContext(Calendar)
  const [status, setStatus] = useState('idle')
  const [error, setError] = useState('')
  useEffect(() => {
    if (!clientId || window.google?.accounts?.oauth2) return
    const script = document.createElement('script')
    script.src = 'https://accounts.google.com/gsi/client'
    script.onload = () => setStatus('idle')
    script.onerror = () => setStatus('failed')
    setStatus('loading')
    document.head.append(script)
    return () => script.remove()
  }, [])

  async function connect() {
    setStatus('busy')
    setError('')
    try {
      setConnection(await identify(await authorize(), reader))
    } catch {
      setError('Could not connect. Allow the Google popup and approve calendar access to try again.')
    } finally {
      setStatus('idle')
    }
  }

  return <main className="feed-page">
    <Link className="back-link" to="/feed">← Your briefing</Link>
    <header className="feed-header"><p className="eyebrow">Profile</p><h1>Connected Services</h1></header>
    <section className="story-card">
      <h2>Google Calendar</h2>
      <p>Choose Follow up on a summary or saved article to schedule time to revisit it.</p>
      {connection ? <>
        <p>Connected as {connection.email} for this tab. Reloading ends this session.</p>
        <button className="secondary-button" onClick={() => setConnection(null)}>End session</button>
      </> : !clientId || status === 'failed' ?
        <p>Direct connection is unavailable. You can still open a draft and save it in Google Calendar.</p> : <>
        <p>Connect for this tab to add events directly. The first event creates a News Follow-ups calendar.
          Google shares your email and allows this app to manage events on calendars it creates.</p>
        <button className="primary-button" disabled={status !== 'idle'} onClick={connect}>
          {status === 'busy' ? 'Connecting…' : 'Connect Google Calendar'}
        </button>
      </>}
      {error && <p role="alert">{error}</p>}
    </section>
    <p>Gmail connections are planned.</p>
  </main>
}

function tomorrow() {
  const date = new Date()
  date.setDate(date.getDate() + 1)
  date.setHours(9, 0, 0, 0)
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
}

export default function CalendarFollowUp({ article }) {
  const { connection } = useContext(Calendar)
  const [when, setWhen] = useState(tomorrow)
  const [status, setStatus] = useState('')
  const start = new Date(when)
  const busy = status === 'saving'

  async function submit(e) {
    e.preventDefault()
    if (busy) return
    if (!(start.getTime() > Date.now()) || start.getHours() !== Number(when.slice(11, 13))) {
      setStatus('invalid')
      return
    }
    const event = followUp(article, start)
    if (!connection) {
      window.open(draftUrl(event), '_blank', 'noopener,noreferrer')
      setStatus('draft')
      return
    }
    setStatus('saving')
    try {
      await schedule(connection, event)
      setStatus('saved')
    } catch (error) {
      setStatus(error.status === 401 ? 'expired' : 'failed')
    }
  }

  return <details className="calendar-follow-up">
    <summary>Follow up</summary>
    <form onSubmit={submit}>
      <label>Start time (local)
        <input required type="datetime-local" value={when} disabled={busy}
          onChange={(e) => { setWhen(e.target.value); setStatus('') }} />
      </label>
      <p>15 minutes · Shares the headline, publisher and original link with Google Calendar.</p>
      <p>{connection ? `News Follow-ups · ${connection.email} · Reminder 10 minutes before`
        : 'Review the draft, choose a reminder and save in Google Calendar.'}</p>
      <button className="secondary-button" disabled={busy || status === 'saved'}>
        {busy ? 'Adding…' : connection ? 'Add to Google Calendar' : 'Open Google Calendar draft ↗'}
      </button>
      {status === 'invalid' && <p role="alert">Choose a valid future time.</p>}
      {status === 'saved' && <p role="status">Added to News Follow-ups.</p>}
      {status === 'draft' && <p role="status">If no tab opened, allow popups and try again.</p>}
      {status === 'expired' && <p role="alert">Reconnect in Connected Services to add events directly.</p>}
      {status === 'failed' && <p role="alert">Could not confirm the event. Check Google Calendar before retrying.</p>}
    </form>
  </details>
}
