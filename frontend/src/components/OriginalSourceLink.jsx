import { useEffect, useRef, useState } from 'react'
import { markOriginalOpened } from '../api.js'
import { trackActivity } from '../activity.js'

// Keep the real external link usable even when saving its open status fails.
export default function OriginalSourceLink({ article, onSaved, children, ...linkProps }) {
  const [error, setError] = useState(false)
  const [saving, setSaving] = useState(false)
  const active = useRef(true)
  const inFlight = useRef(false)
  const saved = useRef(false)

  useEffect(() => {
    active.current = true
    return () => { active.current = false }
  }, [])

  async function saveOpen() {
    if (article.original_opened_at || saved.current || inFlight.current) return
    inFlight.current = true
    setSaving(true)
    try {
      const status = await markOriginalOpened(article.id)
      saved.current = true
      if (active.current) {
        onSaved(article.id, status.original_opened_at)
        setError(false)
      }
    } catch {
      if (active.current) setError(true)
    } finally {
      inFlight.current = false
      if (active.current) setSaving(false)
    }
  }

  function openSource() {
    trackActivity('source_open', { article_id: article.id })
    saveOpen()
  }

  return <>
    <a {...linkProps} href={article.url} target="_blank" rel="noopener noreferrer"
      onClick={(event) => { if (event.button === 0) openSource() }}
      onAuxClick={(event) => { if (event.button === 1) openSource() }}>
      {children}
    </a>
    {error && <div className="source-save-error" role="alert">
      <p>Could not save original-open status. The source link still works.</p>
      <button type="button" className="secondary-button" disabled={saving} onClick={saveOpen}>
        Retry saving original-open status
      </button>
    </div>}
  </>
}
