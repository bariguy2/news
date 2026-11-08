import { Link } from 'react-router-dom'
import useSavedArticles from '../useSavedArticles.js'
import { trackActivity } from '../activity.js'

export default function Profile() {
  const { articles, error, toggle } = useSavedArticles()

  return (
    <main className="feed-page">
      <Link className="back-link" to="/feed"><span aria-hidden="true">←</span> Your briefing</Link>
      <header className="feed-header">
        <p className="eyebrow">Profile</p>
        <h1>Saved articles</h1>
        <p className="lede">Articles you save are kept in this browser.</p>
      </header>
      {error && <p role="alert">{error}</p>}
      {articles.length === 0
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
                <button type="button" className="secondary-button" aria-label={`Remove saved article: ${article.title}`}
                  onClick={() => toggle(article)}>Remove</button>
              </div>
            </article>
          ))}
        </section>}
    </main>
  )
}
