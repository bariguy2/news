import { useState } from 'react'
import teamBadges from '../data/teamBadges.json'


function TeamMark({ label, badge }) {
  const [failed, setFailed] = useState(false)
  const logo = badge?.logo && `${import.meta.env.BASE_URL ?? '/'}${badge.logo.replace(/^\//, '')}`
  return <span className="team-mark" aria-hidden="true"
    style={{ backgroundColor: logo && !failed ? badge?.logoBackground ?? '#ffffff' : '#ffffff' }}>
    {logo && !failed ? <img src={logo} alt="" width="20" height="20" loading="lazy" decoding="async"
      onError={() => setFailed(true)} />
      : <span className="team-mark-fallback">{label.split(/\s+/).map((word) => word[0]).slice(0, 2).join('')}</span>}
  </span>
}


export default function ArticleTags({ tags = [] }) {
  if (!tags?.length) return null
  return <ul className="article-tags" aria-label="Article topics and teams">
    {tags.map((tag) => {
      const badge = tag.kind === 'team' && Object.hasOwn(teamBadges, tag.label) ? teamBadges[tag.label] : null
      return <li className={`article-tag${tag.kind === 'team' ? ' article-tag-team' : ''}`}
        key={`${tag.kind}:${tag.parent ?? ''}:${tag.label}`} style={badge ? { '--tag-accent': badge.color } : undefined}>
        {tag.kind === 'team' && <TeamMark label={tag.label} badge={badge} />}
        <span className="article-tag-label">{tag.label}</span>
      </li>
    })}
  </ul>
}
