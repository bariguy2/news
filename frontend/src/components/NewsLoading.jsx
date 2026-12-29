export default function NewsLoading({ collecting = false, dateLabel, showPreview = true }) {
  let heading = 'Loading your briefing'
  let description = 'Getting the latest stories for your briefing. This should only take a moment.'
  if (dateLabel) {
    heading = 'Fetching articles'
    description = `Looking for stories from ${dateLabel} (UTC). Matching articles will appear automatically.`
  } else if (collecting) {
    heading = 'Gathering your headlines'
    description = 'We’re checking news sources for your selected interests. Stories will appear here as they arrive.'
  }
  return <section className="news-loading" aria-busy="true" aria-label="News loading">
    <div className="news-loading-status" role="status">
      <span className="news-loading-spinner" aria-hidden="true" />
      <div>
        <p className="eyebrow">Your next read is on its way</p>
        <h2>{heading}</h2>
        <p>{description}</p>
      </div>
    </div>
    {showPreview && <div className="news-loading-preview" aria-hidden="true">
      {[0, 1, 2].map((index) => <div className="news-loading-card" key={index}>
        <span className="news-loading-line news-loading-tag" />
        <span className="news-loading-line news-loading-title" />
        <span className="news-loading-line news-loading-short" />
      </div>)}
    </div>}
  </section>
}
