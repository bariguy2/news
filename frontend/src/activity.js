// Best-effort activity transport, independent of reader API success/failure.
// No persistent browsing history: only the opt-out choice is kept locally.
const privacyKey = 'news.activity.disabled'
let sessionPromise = null
let drainPromise = Promise.resolve()
let draining = false
let backlog = []
let epoch = 0

export function activityEnabled() {
  try { return localStorage.getItem(privacyKey) !== '1' } catch { return false }
}

export function activityId() {
  return globalThis.crypto?.randomUUID?.()
}

export function activityHeaders() {
  const id = activityEnabled() && activityId()
  return id ? { 'X-Activity-Event': id } : {}
}

async function post(path, body) {
  const controller = new AbortController()
  const timeout = setTimeout(() => controller.abort(), 5000)
  try {
    return await fetch(`/api/activity/${path}`, { method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      keepalive: true, signal: controller.signal })
  } finally { clearTimeout(timeout) }
}

export function ensureActivitySession() {
  if (!activityEnabled()) return Promise.resolve(false)
  if (!sessionPromise) {
    const establish = () => post('session', {}).then((response) => response.ok)
    sessionPromise = (globalThis.navigator?.locks
      ? navigator.locks.request('news-activity-session', establish) : establish()).catch(() => false)
      .finally(() => { sessionPromise = null })
  }
  return sessionPromise
}

export function trackActivity(kind, fields = {}) {
  if (!activityEnabled()) return
  const id = fields.id || activityId()
  if (!id) return
  backlog = [...backlog, { event: { id, kind, ...fields }, queuedAt: performance.now() }].slice(-20)
  if (draining) return
  const currentEpoch = epoch
  draining = true
  drainPromise = (async () => {
    if (!await ensureActivitySession()) return
    while (backlog.length && currentEpoch === epoch && activityEnabled()) {
      const records = backlog.splice(0, 20).filter((entry) => performance.now() - entry.queuedAt <= 60000)
      if (!records.length) continue
      const events = records.map((entry) => entry.event)
      let accepted = false
      try { accepted = (await post('events', { events })).ok } catch { /* retry on a later action/tick */ }
      if (!accepted) {
        if (currentEpoch === epoch && activityEnabled()) backlog = [...records, ...backlog].slice(-20)
        return
      }
    }
  })().catch(() => {}).finally(() => { draining = false })
}

export function forgetActivity() {
  epoch += 1
  backlog = []
  // Deletion follows this tab's in-flight write; failed deletion is retried on
  // the next reader visit while opted out. Aggregates have no session identity.
  return drainPromise.catch(() => {}).then(() => post('forget', {})).catch(() => {})
}

export function setActivityEnabled(enabled) {
  try { localStorage.setItem(privacyKey, enabled ? '0' : '1') } catch { return }
  if (!enabled) forgetActivity()
  window.dispatchEvent(new Event('news-activity-change'))
}

if (typeof window !== 'undefined') window.addEventListener('storage', (event) => {
  if (event.key === privacyKey && !activityEnabled()) forgetActivity()
})

export function startViewing({ articleId, versionId, viewId }, environment = {}) {
  const doc = environment.document || document
  const win = environment.window || window
  const clock = environment.clock || (() => performance.now())
  const emit = environment.emit || trackActivity
  const allowed = environment.enabled || activityEnabled
  let previous = null
  let currentView = viewId
  function tick() {
    const current = clock()
    if (previous !== null) {
      const delta = current - previous
      // Drop delayed ticks after sleep; do not infer time from a long absence.
      if (allowed() && delta > 0 && delta <= 15000) emit('view_time', {
        view_id: currentView, milliseconds: Math.floor(delta),
      })
    }
    previous = !doc.hidden && doc.hasFocus() && allowed() ? current : null
  }
  function pause() { tick(); previous = null }
  function resume() { previous = !doc.hidden && doc.hasFocus() && allowed() ? clock() : null }
  function privacyChanged(event) {
    if (event.type === 'storage' && event.key !== privacyKey) return
    previous = null
    if (allowed() && !doc.hidden) {
      currentView = activityId()
      if (currentView) emit('summary_open', { id: currentView, view_id: currentView, article_id: articleId, version_id: versionId })
    }
    resume()
  }
  const interval = win.setInterval(tick, 10000)
  doc.addEventListener('visibilitychange', tick)
  win.addEventListener('blur', pause)
  win.addEventListener('focus', resume)
  win.addEventListener('pagehide', pause)
  win.addEventListener('pageshow', resume)
  win.addEventListener('news-activity-change', privacyChanged)
  win.addEventListener('storage', privacyChanged)
  emit('summary_open', { id: viewId, view_id: viewId, article_id: articleId, version_id: versionId })
  resume()
  return () => {
    pause()
    win.clearInterval(interval)
    doc.removeEventListener('visibilitychange', tick)
    win.removeEventListener('blur', pause)
    win.removeEventListener('focus', resume)
    win.removeEventListener('pagehide', pause)
    win.removeEventListener('pageshow', resume)
    win.removeEventListener('news-activity-change', privacyChanged)
    win.removeEventListener('storage', privacyChanged)
  }
}
