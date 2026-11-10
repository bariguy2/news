import { useState } from 'react'
import countryCodes from '../data/countryCodes.json'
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


function CountryFlag({ label }) {
  if (!Object.hasOwn(countryCodes, label)) return null
  // Flag emoji are pairs of regional indicators corresponding to the country code.
  const indicators = Array.from(countryCodes[label], (letter) => 0x1F1E6 + letter.charCodeAt(0) - 65)
  return <span className="country-flag" aria-hidden="true">{String.fromCodePoint(...indicators)}</span>
}


export default function ArticleTags({ tags = [] }) {
  if (!tags?.length) return null
  return <ul className="article-tags" aria-label="Article tags">
    {tags.map((tag) => {
      const badge = tag.kind === 'team' && Object.hasOwn(teamBadges, tag.label) ? teamBadges[tag.label] : null
      return <li className={`article-tag article-tag-${tag.kind}`}
        key={`${tag.kind}:${tag.parent ?? ''}:${tag.label}`} style={badge ? { '--tag-accent': badge.color } : undefined}>
        {tag.kind === 'team' && <TeamMark label={tag.label} badge={badge} />}
        {tag.kind === 'country' && <CountryFlag label={tag.label} />}
        <span className="article-tag-label">{tag.label}</span>
      </li>
    })}
  </ul>
}
