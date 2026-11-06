export default function ArticleBookmark({ article, savedArticles }) {
  const saved = savedArticles.articles.some((item) => item.url === article.url)
  return (
    <button type="button" className="story-bookmark" aria-pressed={saved}
      disabled={savedArticles.loading || savedArticles.pending[article.url]}
      aria-label={`Save article: ${article.title}`} onClick={() => savedArticles.toggle(article)}>
      <svg viewBox="0 0 24 24" width="20" height="20" fill={saved ? 'currentColor' : 'none'}
        stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round" aria-hidden="true">
        <path d="M6 4h12v16l-6-4-6 4z" />
      </svg>
      <span className="story-bookmark-hint" aria-hidden="true">{saved ? 'Remove bookmark' : 'Save'}</span>
    </button>
  )
}
