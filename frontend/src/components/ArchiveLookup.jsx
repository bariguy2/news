import { useEffect, useState } from 'react'
import { getArchiveStatus, requestArchive } from '../api.js'

function message(status, hasArticles) {
  const sources = status.sources.join(' and ')
  switch (status.state) {
    case 'outside_window': return 'Archive fetches cover the past 30 UTC dates.'
    case 'unavailable': return 'Archive coverage is unavailable for your selected categories or publisher.'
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

export default function ArchiveLookup({ day, publisher, hasArticles, onRefresh, onChecking }) {
  const [status, setStatus] = useState(null)
  const [attempt, setAttempt] = useState(0)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    onChecking(true)
    let timer
    let submitted = false
    let busyRetries = 0
    let waiting = false
    let paused = false

    async function check() {
      if (!active) return
      if (document.hidden) { paused = true; return }
      try {
        let result = await getArchiveStatus(day, publisher)
        if (!active) return
        if (document.hidden) { paused = true; return }
        if (result.can_fetch && result.state !== 'fetching' && !submitted) {
          submitted = true
          onChecking(true)
          setStatus({ ...result, state: 'fetching' })
          result = await requestArchive(day, publisher)
          if (!active) return
          onRefresh()
        } else if (waiting && result.state !== 'fetching') {
          onRefresh()
        }
        setStatus(result)
        waiting = result.state === 'fetching'
        onChecking(waiting)
        if (waiting) timer = window.setTimeout(check, 3000)
        else if (!result.can_fetch && result.retry_after_seconds) {
          timer = window.setTimeout(check, result.retry_after_seconds * 1000)
        }
      } catch (reason) {
        if (!active) return
        if (reason?.status === 429 && busyRetries++ < 4) {
          submitted = false
          timer = window.setTimeout(check, busyRetries * 1500)
        } else {
          onChecking(false)
          setError('Could not finish checking the archive. Stored stories are still available.')
        }
      }
    }

    function resume() {
      if (!document.hidden && paused) {
        paused = false
        check()
      }
    }
    document.addEventListener('visibilitychange', resume)
    timer = window.setTimeout(check, 350)
    return () => {
      active = false
      onChecking(false)
      window.clearTimeout(timer)
      document.removeEventListener('visibilitychange', resume)
    }
  }, [day, publisher, attempt, onRefresh, onChecking])

  // The feed owns the shared loading panel through the final list refresh.
  if (!error && (!status || status.state === 'fetching')) return null

  return (
    <div className="article-calendar-archive">
      <p role="status">{error || message(status, hasArticles)}</p>
      {(error || (status?.state === 'limited' && status.can_fetch)) && (
        <button type="button" className="secondary-button" onClick={() => {
          setError('')
          setStatus(null)
          setAttempt((value) => value + 1)
        }}>Retry archive fetch</button>
      )}
    </div>
  )
}
