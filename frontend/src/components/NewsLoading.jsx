export default function NewsLoading({ collecting = false }) {
  return <section className="news-loading" aria-busy="true" aria-label="News loading">
    <div className="news-loading-status" role="status">
      <span className="news-loading-spinner" aria-hidden="true" />
      <div>
        <p className="eyebrow">Your next read is on its way</p>
        <h2>{collecting ? 'Gathering your headlines' : 'Loading your briefing'}</h2>
        <p>{collecting
          ? 'We’re checking news sources for your selected interests. Stories will appear here as they arrive.'
          : 'Getting the latest stories for your briefing. This should only take a moment.'}</p>
      </div>
    </div>
    <div className="news-loading-preview" aria-hidden="true">
      {[0, 1, 2].map((index) => <div className="news-loading-card" key={index}>
        <span className="news-loading-line news-loading-tag" />
        <span className="news-loading-line news-loading-title" />
        <span className="news-loading-line news-loading-short" />
      </div>)}
    </div>
  </section>
}
