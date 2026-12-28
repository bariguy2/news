import { useEffect, useState } from 'react'
import { getArchiveStatus, requestArchive } from '../api.js'

function message(status, hasArticles) {
  const sources = status.sources.join(' and ')
  switch (status.state) {
    case 'outside_window': return 'Archive fetches cover the past 30 UTC dates.'
    case 'unavailable': return 'Archive coverage is unavailable for your selected categories or publisher.'
    case 'ready': return `Search the ${sources} archive for more headlines on this date.`
    case 'fetching': return 'Checking archive sources…'
    case 'checked':
      return hasArticles !== false
        ? `Archive sources checked: ${sources}.`
        : `No matching articles found after checking ${sources}. Other publishers may have coverage.`
    case 'limited':
      return status.can_fetch
        ? `Archive coverage is incomplete for ${sources}. You can try again.`
        : `Archive coverage is limited for ${sources}.`
  }
}

export default function ArchiveLookup({ day, publisher, hasArticles, onRefresh }) {
  const [status, setStatus] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (busy || error) return
    // Refresh an in-progress lookup started in another view, or release a cooldown.
    const delay = !status ? 0 : status.state === 'fetching' ? 3000
      : !status.can_fetch && status.retry_after_seconds ? status.retry_after_seconds * 1000 : null
    if (delay === null) return
    let active = true
    const timer = window.setTimeout(async () => {
      try {
        const result = await getArchiveStatus(day, publisher)
        if (!active) return
        setStatus(result)
        if (status?.state === 'fetching' && result.state !== 'fetching') onRefresh()
      } catch {
        if (active) setError('Could not check archive coverage. Try again.')
      }
    }, delay)
    return () => { active = false; window.clearTimeout(timer) }
  }, [day, publisher, status, busy, error, onRefresh])

  async function fetchArticles() {
    setBusy(true)
    setError('')
    try {
      const result = await requestArchive(day, publisher)
      setStatus(result)
      onRefresh()
    } catch {
      setError('Could not finish the archive fetch. Please try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="article-calendar-archive">
      <p role="status">{busy ? 'Fetching archived articles…' : error || (status
        ? message(status, hasArticles) : 'Checking archive coverage…')}</p>
      {status?.can_fetch && status.state !== 'fetching' && (
        <button type="button" className="secondary-button" disabled={busy} onClick={fetchArticles}>
          {status.state === 'limited' || error ? 'Retry archive fetch' : hasArticles ? 'Look for more articles' : 'Fetch articles'}
        </button>
      )}
      {error && !status?.can_fetch && <button type="button" className="secondary-button" onClick={() => {
        setStatus(null)
        setError('')
      }}>Retry coverage check</button>}
    </div>
  )
}
