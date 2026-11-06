import { Link } from 'react-router-dom'
import useSavedArticles from '../useSavedArticles.js'
import { trackActivity } from '../activity.js'
import { useState } from 'react'
import { authClient } from '../auth.js'
import { saveBookmark } from '../api.js'

export default function Profile({ user }) {
  const { articles, loading, pending, error, toggle } = useSavedArticles()
  const [actionError, setActionError] = useState('')
  const [busy, setBusy] = useState(false)
  const [legacy] = useState(() => {
    try {
      const saved = JSON.parse(window.localStorage.getItem('news.savedArticles'))
      return Array.isArray(saved) && saved.length > 0
    } catch { return false }
  })

  async function importLegacy() {
    setBusy(true)
    setActionError('')
    try {
      const saved = JSON.parse(window.localStorage.getItem('news.savedArticles'))
      for (const article of saved) await saveBookmark(article)
      window.localStorage.removeItem('news.savedArticles')
      window.location.reload()
    } catch {
      setActionError('Could not import every bookmark. Your browser copy is retained. You can retry safely.')
      setBusy(false)
    }
  }

  async function signOut() {
    setBusy(true)
    try {
      const { error } = await authClient.auth.signOut({ scope: 'local' })
      if (error) throw error
    } catch {
      setActionError('Could not sign out. Please try again.')
      setBusy(false)
    }
  }

  return (
    <main className="feed-page">
      <Link className="back-link" to="/feed"><span aria-hidden="true">←</span> Your briefing</Link>
      <header className="feed-header">
        <p className="eyebrow">Profile</p>
        <h1>Saved articles</h1>
        <p className="lede">Articles you save are kept {user ? 'in your account' : 'in the database'}.</p>
        {user && <div className="profile-account">
          <p>{user.email}</p>
          <button className="secondary-button" disabled={busy} onClick={signOut}>Sign out</button>
        </div>}
        {legacy && <div className="profile-import">
          <p>You have bookmarks saved in this browser. Import them {user ? 'into this account' : 'into the database'}?</p>
          <button className="secondary-button" disabled={busy} onClick={importLegacy}>
            {busy ? 'Please wait…' : 'Import browser bookmarks'}
          </button>
        </div>}
      </header>
      {error && <p role="alert">{error}</p>}
      {actionError && <p role="alert">{actionError}</p>}
      {loading ? <p role="status">Loading saved articles…</p> : articles.length === 0
        ? <p className="empty-state">Use Save on any article in your briefing to find it here later.</p>
        : <section className="story-list" aria-label="Saved articles">
          {articles.map((article) => (
            <article className="story-card" key={article.url}>
              <p className="eyebrow">{article.source}</p>
              <h2>{article.title}</h2>
              <div className="story-card-actions">
                <a className="story-original-link" href={article.url} target="_blank" rel="noopener noreferrer"
                  onClick={() => trackActivity('source_open', { article_id: article.id })}
                  onAuxClick={(event) => { if (event.button === 1) trackActivity('source_open', { article_id: article.id }) }}>
                  Read original <span aria-hidden="true">↗</span>
                </a>
                <button type="button" className="secondary-button" disabled={pending[article.url]}
                  aria-label={`Remove saved article: ${article.title}`}
                  onClick={() => toggle(article)}>Remove</button>
              </div>
            </article>
          ))}
        </section>}
    </main>
  )
}
