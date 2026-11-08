import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { activityId } from '../activity.js'
import './Dashboard.css'

async function operatorFetch(path, { csrf, ...options } = {}) {
  const controller = new AbortController()
  const cancel = () => controller.abort()
  options.signal?.addEventListener('abort', cancel, { once: true })
  if (options.signal?.aborted) cancel()
  const timeout = setTimeout(cancel, 10000)
  try {
    const response = await fetch(`/api/operator/${path}`, { credentials: 'same-origin', ...options, signal: controller.signal,
      headers: { 'Content-Type': 'application/json', ...(csrf ? { 'X-CSRF-Token': csrf } : {}) } })
    if (!response.ok) {
      const body = await response.json().catch(() => ({}))
      const error = new Error(typeof body.detail === 'string' ? body.detail : 'Operator request failed')
      error.status = response.status
      throw error
    }
    return await response.json()
  } finally {
    clearTimeout(timeout)
    options.signal?.removeEventListener('abort', cancel)
  }
}

const stamp = (value) => value ? new Date(value).toLocaleString() : 'Unknown'
const duration = (value) => value == null ? 'Not measured' : `${(value / 1000).toFixed(1)} s`
const money = (value) => `$${(value / 1e9).toFixed(4)}`
const count = (report, metric) => report.metrics[metric]?.samples || 0
const total = (report, metric) => report.metrics[metric]?.total || 0

function Card({ label, value, note, warning = false }) {
  return <div className={`operator-card${warning ? ' operator-card-warning' : ''}`}><span>{label}</span><strong>{value}</strong>{note && <small>{note}</small>}</div>
}

function Trend({ report, metrics, label, average = false }) {
  const rows = new Map()
  const samples = new Map()
  for (const entry of report.series) {
    if (metrics.includes(entry.metric)) {
      rows.set(entry.day, (rows.get(entry.day) || 0) + (average ? entry.total : entry.samples))
      samples.set(entry.day, (samples.get(entry.day) || 0) + entry.samples)
    }
  }
  const dates = Array.from({ length: report.window.days }, (_, index) => {
    const date = new Date(`${report.window.from}T00:00:00Z`)
    date.setUTCDate(date.getUTCDate() + index)
    const day = date.toISOString().slice(0, 10)
    return { day, value: average ? (samples.get(day) ? rows.get(day) / samples.get(day) / 1000 : null) : rows.get(day) || 0 }
  })
  const max = Math.max(1, ...dates.map((row) => row.value))
  return <section className="operator-panel"><h2>{label}</h2>
    <div className="operator-bars" aria-hidden="true">{dates.map((row) =>
      <div key={row.day} title={`${row.day}: ${row.value}`}>
        <span style={{ height: row.value == null ? 0 : `${100 * row.value / max}%` }} />
      </div>)}</div>
    <p className="operator-caption">{dates[0].day} — {dates.at(-1).day} · {average ? 'UTC daily measured averages (seconds)' : 'UTC daily recorded totals'}</p>
    <details><summary>View chart data</summary><div className="operator-table" tabIndex={0} role="region" aria-label={`${label} data`}>
      <table><thead><tr><th>Date (UTC)</th><th>{average ? 'Average seconds' : 'Recorded count'}</th></tr></thead>
      <tbody>{dates.map((row) => <tr key={row.day}><td>{row.day}</td><td>{row.value == null ? 'Not measured' : average ? row.value.toFixed(1) : row.value}</td></tr>)}</tbody></table></div></details>
  </section>
}

function Health({ report, propose }) {
  const statuses = report.article_status_counts
  const selected = report.sources.filter((source) => source.selected)
  const unhealthy = selected.filter((source) => source.state !== 'healthy').length
  return <>
    <div className="operator-cards">
      <Card label="Database" value={report.database} />
      {Object.entries(report.workers).map(([name, worker]) => <Card key={name} label={name === 'collector' ? 'Collector' : 'Summary worker'}
        value={worker.state} warning={!['idle', 'running'].includes(worker.state)} note={`Last checkpoint: ${stamp(worker.last_checkpoint)}`} />)}
      <Card label="Sources needing attention" value={unhealthy} warning={unhealthy > 0} note={selected.length ? `${selected.length} selected sources` : 'No active sources selected'} />
      <Card label="Pending summaries" value={statuses.pending || 0} note={`${report.queue.processing} with recent processing evidence`} />
      <Card label="Failed summaries retained" value={statuses.failed || 0} warning={statuses.failed > 0} />
      <Card label="Oldest pending request" value={stamp(report.queue.oldest_request)} note={`${report.queue.unknown_request_times} pending request times unknown`} />
    </div>
    <div className="operator-grid">
      <Trend report={report} metrics={['summary_saved']} label="Summaries published" />
      <Trend report={report} metrics={['fetch_failed', 'summary_failed']} label="Collection and summary failures" />
    </div>
    <section className="operator-panel"><h2>Summary speed</h2>
      <p>Completed-stage averages, including unsuccessful generation returns and committed failure states. Queue timing requires a known request time.</p>
      <div className="operator-cards">{[['queue_ms', 'Queue wait'], ['extraction_ms', 'Extraction'], ['generation_ms', 'Generation'], ['summary_commit_ms', 'Save transaction']].map(([key, label]) =>
        <Card key={key} label={label} value={duration(report.metrics[key]?.average_ms)} note={`${report.metrics[key]?.samples || 0} measured samples`} />)}</div>
    </section>
    <Trend report={report} metrics={['generation_ms']} label="Generation speed over time" average />
    <section className="operator-panel"><h2>Source health</h2><p>Disabled and unselected sources are inactive. Refresh respects backoff and publisher cooldowns.</p>
      <div className="operator-table" tabIndex={0} role="region" aria-label="Source health data"><table><thead><tr><th>Source</th><th>State</th><th>Last success</th><th>Next attempt</th><th>Actions</th></tr></thead>
        <tbody>{report.sources.map((source) => <tr key={source.feed_id}>
          <th scope="row">{source.name}<small>{source.category}</small></th><td><span className={`operator-state state-${source.state}`}>{source.state}</span>
            {source.error_code && <small>{source.error_code} {source.http_status || ''}</small>}</td>
          <td>{stamp(source.last_success_at)}</td><td>{stamp(source.next_fetch_at)}</td>
          <td><div className="operator-actions"><button disabled={!source.selected} onClick={() => propose({ kind: 'refresh_source', source_id: source.feed_id }, `Request a refresh of ${source.name}? Cooldowns still apply.`)}>Refresh</button>
            <button onClick={() => propose({ kind: 'set_source_enabled', source_id: source.feed_id, enabled: !source.enabled }, `${source.enabled ? 'Disable' : 'Enable'} ${source.name}? Stored articles are retained.`)}>{source.enabled ? 'Disable' : 'Enable'}</button></div></td>
        </tr>)}</tbody></table></div>
    </section>
    <section className="operator-panel"><h2>AI usage estimates</h2>
      <p>List-price estimates, including reservations for uncertain calls; these are not invoices. Budgets below are for the current UTC month.</p>
      <p>{count(report, 'ai_retry')} automatic provider retries recorded in this window.</p>
      <div className="operator-cards">{report.budgets.map((budget) => <Card key={budget.scope} label={`${budget.scope} budget remaining`} value={money(budget.remaining_nano)} note={`${money(budget.used_nano)} accounted of ${money(budget.limit_nano)}`} />)}</div>
      <div className="operator-table" tabIndex={0} role="region" aria-label="AI usage data"><table><thead><tr><th>Scope</th><th>Outcome</th><th>Attempts</th><th>Estimated cost</th></tr></thead>
        <tbody>{report.ai_attempts.map((row) => <tr key={`${row.scope}:${row.status}`}><td>{row.scope}</td><td>{row.status}</td><td>{row.attempts}</td><td>{money(row.estimated_nano)}</td></tr>)}</tbody></table></div>
      {!report.ai_attempts.length && <p>No AI attempts recorded in this window.</p>}
    </section>
    <section className="operator-panel"><h2>Recovery</h2>
      <p>Retry up to 20 retained failed summaries. Successful and pending summaries are never regenerated by this action.</p>
      <button disabled={!report.failed_article_ids.length} onClick={() => propose({ kind: 'retry_failed', article_ids: report.failed_article_ids },
        `Retry these ${report.failed_article_ids.length} failed articles: ${report.failed_article_ids.join(', ')}? AI usage may be incurred within existing budgets.`)}>Review failed-summary retry</button>
      <h3>Failures and unsettled AI attempts · last 24 hours</h3>
      <p>Reserved attempts may still be running or awaiting reconciliation; they are not confirmed failures.</p>
      <ul>{report.recent_feed_failures.map((row) => <li key={row.run_id}>Source {row.feed_id}: {row.outcome} · {stamp(row.started_at)} · run {row.run_id}</li>)}
        {report.recent_ai_non_success.map((row) => <li key={row.attempt_id}>AI attempt {row.attempt_id}: {row.status} · {stamp(row.created_at)}</li>)}</ul>
      {!report.recent_feed_failures.length && !report.recent_ai_non_success.length && <p>No recent failures or unsettled AI attempts reported.</p>}
      <details><summary>Recent operator actions</summary><ul>{report.actions.map((row, index) => <li key={index}>{row.kind}: {row.outcome} · {stamp(row.created_at)}</li>)}</ul></details>
    </section>
  </>
}

function Activity({ report }) {
  const views = count(report, 'measured_views')
  return <>
    {report.activity_enabled === false && <p className="operator-warning">Activity collection is disabled on the server. Historical observations are still shown.</p>}
    <p>Browser sessions are not people. Actions and summary viewing time are approximate recorded observations; polling does not count as activity.</p>
    <div className="operator-cards">
      <Card label="Recently active sessions" value={report.active_sessions} note="Meaningful action in the last 5 minutes" />
      <Card label="Summary requests" value={['request_queued', 'request_pending', 'request_done'].reduce((n, key) => n + count(report, key), 0)}
        note={`${count(report, 'request_queued')} queued · ${count(report, 'request_pending')} already pending · ${count(report, 'request_done')} already saved`} />
      <Card label="Summary opens" value={count(report, 'summary_open')} />
      <Card label="Source opens" value={count(report, 'source_open')} />
      <Card label="Average summary viewing time" value={duration(views ? total(report, 'view_ms') / views : null)} note={`${views} measured views · foreground time, not verified reading`} />
    </div>
    <div className="operator-grid"><Trend report={report} metrics={['active_sessions_daily']} label="Daily active sessions" />
      <Trend report={report} metrics={['summary_open']} label="Summary opens" /></div>
    <p>Daily session counts are distinct within each day. Adding days does not produce a unique-person count.
      Views crossing UTC midnight are measured as separate daily segments.</p>
    <section className="operator-panel"><h2>Summary viewing time by article</h2><p>Top 20 measured summary versions. Longer time can indicate interest, confusion or an unattended screen.</p>
      <div className="operator-table" tabIndex={0} role="region" aria-label="Summary viewing data"><table><thead><tr><th>Article / version</th><th>Measured views</th><th>Total</th><th>Average</th></tr></thead>
        <tbody>{report.viewing.map((row) => <tr key={row.version_id}><th scope="row">{row.article_id ? <Link to={`/article/${row.article_id}`}>Article {row.article_id}</Link> : 'Expired article'}<small>{row.version_id}</small></th>
          <td>{row.measured_views}</td><td>{duration(row.milliseconds)}</td><td>{duration(row.measured_views ? row.milliseconds / row.measured_views : null)}</td></tr>)}</tbody></table></div>
      {!report.viewing.length && <p>No measured summary views in this window.</p>}
    </section>
  </>
}

export default function Dashboard() {
  const [csrf, setCsrf] = useState(null)
  const [password, setPassword] = useState('')
  const [checking, setChecking] = useState(true)
  const [error, setError] = useState('')
  const [data, setData] = useState(null)
  const [days, setDays] = useState(1)
  const [tab, setTab] = useState('health')
  const [revision, setRevision] = useState(0)
  const [pending, setPending] = useState(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const confirmation = useRef(null)
  const actionTrigger = useRef(null)

  useEffect(() => {
    if (pending) {
      confirmation.current?.focus()
      confirmation.current?.scrollIntoView?.({ block: 'center', behavior: 'instant' })
    }
  }, [pending])

  useEffect(() => {
    let active = true
    operatorFetch('session').then((result) => { if (active) setCsrf(result.csrf) })
      .catch(() => {}).finally(() => { if (active) setChecking(false) })
    return () => { active = false }
  }, [])

  useEffect(() => {
    if (!csrf) return
    const controller = new AbortController()
    let inFlight = false
    let active = true
    setData(null)
    async function refresh() {
      if (document.hidden || inFlight || !active) return
      inFlight = true
      try {
        const result = await operatorFetch(`report?days=${days}`, { signal: controller.signal })
        if (active) { setData(result); setError('') }
      } catch (failure) {
        if (!active) return
        if (failure.status === 401) { setCsrf(null); setData(null); setPending(null) }
        setError(failure.message)
      } finally { inFlight = false }
    }
    refresh()
    const interval = setInterval(refresh, 15000)
    document.addEventListener('visibilitychange', refresh)
    return () => { active = false; controller.abort(); clearInterval(interval); document.removeEventListener('visibilitychange', refresh) }
  }, [csrf, days, revision])

  async function signIn(event) {
    event.preventDefault(); setBusy(true); setError('')
    try { const result = await operatorFetch('login', { method: 'POST', body: JSON.stringify({ password }) }); setCsrf(result.csrf); setPassword('') }
    catch (failure) { setError(failure.message) }
    finally { setBusy(false) }
  }
  function propose(body, description) {
    actionTrigger.current = document.activeElement
    setPending({ body: { ...body, id: activityId() }, description }); setMessage('')
  }
  function cancelAction() {
    setPending(null)
    actionTrigger.current?.focus()
  }
  async function execute() {
    setBusy(true)
    try {
      const result = await operatorFetch('actions', { method: 'POST', csrf, body: JSON.stringify(pending.body) })
      setMessage(`Action result: ${result.outcome}`); setPending(null); setRevision((value) => value + 1)
    } catch (failure) { setMessage(`Action failed: ${failure.message}. Retrying uses the same action identity.`) }
    finally { setBusy(false) }
  }
  async function signOut() {
    try {
      await operatorFetch('logout', { method: 'POST', csrf })
      setCsrf(null); setData(null); setPending(null); setError('')
    } catch (failure) { setError(failure.message) }
  }

  return <main className="operator-page">
    <header className="operator-header"><div><Link to="/feed" className="back-link">← Your briefing</Link><p className="eyebrow">Local operator</p><h1>Service dashboard</h1></div>
      {csrf && <button onClick={signOut}>Sign out</button>}</header>
    {error && <div className="operator-error" role="alert"><strong>{csrf ? 'Report unavailable — current health is unknown.' : 'Sign-in unavailable.'}</strong><p>{error}</p>
      {data && <p>Showing stale observations from {stamp(data.observed_at)}.</p>}</div>}
    {checking ? <p role="status">Checking operator session…</p> : !csrf ?
      <form className="operator-login operator-panel" onSubmit={signIn}><h2>Operator sign-in</h2><p>Use the local operator password configured for this backend.</p>
        <label htmlFor="operator-password">Password</label><input id="operator-password" type="password" autoComplete="current-password" required value={password} onChange={(event) => setPassword(event.target.value)} />
        <button disabled={busy} type="submit">Sign in</button></form> : <>
        <nav className="operator-toolbar" aria-label="Dashboard views"><div><button aria-pressed={tab === 'health'} onClick={() => setTab('health')}>Service health</button>
          <button aria-pressed={tab === 'activity'} onClick={() => setTab('activity')}>Activity</button></div>
          <label>Reporting window <select value={days} onChange={(event) => setDays(Number(event.target.value))}><option value={1}>Today (UTC)</option><option value={7}>7 days</option><option value={30}>30 days</option></select></label>
          <button onClick={() => setRevision((value) => value + 1)}>Refresh report</button></nav>
        {message && <p role="status">{message}</p>}
        {pending && <section ref={confirmation} tabIndex={-1} className="operator-confirm" aria-label="Confirm recovery action" aria-busy={busy}><h2>Confirm recovery action</h2><p>{pending.description}</p>
          <button disabled={busy || Boolean(error)} onClick={execute}>Confirm action</button><button disabled={busy} onClick={cancelAction}>Cancel</button></section>}
        {!data ? <p role="status">{error ? 'No current report available.' : 'Loading report…'}</p> : <>
          <p className="operator-caption">Observed {stamp(data.observed_at)} · refreshes every 15 seconds while visible · {error ? 'stale' : 'connected'}</p>
          {data.telemetry?.state === 'degraded' && <p className="operator-warning" role="status">
            Some measurements could not be stored. Recovery has not yet been observed for all affected measurements.
            {' '}Last reporting write failure: {stamp(data.telemetry.last_failure_at)}.
            {' '}Refreshing only reads the report; successfully saving the affected types of measurements confirms recovery.
          </p>}
          {data.telemetry?.state === 'recovered' && <details>
            <summary>Reporting recovered — earlier measurements may be missing</summary>
            <p>Recovery confirmed: {stamp(data.telemetry.recovered_at)}.
              {' '}Last reporting write failure: {stamp(data.telemetry.last_failure_at)}.
              {' '}Missing measurements are not restored by refreshing.</p>
          </details>}
          {!data.telemetry && data.telemetry_last_failure && <p className="operator-warning">
            Some measurements could not be stored. Last reporting write failure: {stamp(data.telemetry_last_failure)}.
            {' '}Recovery status is unavailable from this backend. Restart the backend to load the updated reporting status.
          </p>}
          <fieldset className="operator-content" disabled={busy || Boolean(error)}>{tab === 'health' ? <Health report={data} propose={propose} /> : <Activity report={data} />}</fieldset>
          <p className="operator-caption">Counts describe received observations, not guaranteed complete coverage. No historical timings are invented. Raw details: 7 days; aggregates: 30 days. Last operational event: {stamp(data.telemetry_last_event)}.</p>
        </>}
      </>}
  </main>
}
