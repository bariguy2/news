import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { createHash } from 'node:crypto'
import { URL as NodeURL } from 'node:url'
import ArticleTags from './ArticleTags.jsx'
import teamBadges from '../data/teamBadges.json'
import { TEAMS } from '../interests.js'


describe('article subcategory badges', () => {
  it('ships a local logo and published color for every suggested team', () => {
    for (const team of Object.values(TEAMS).flat()) {
      const badge = teamBadges[team]
      expect(badge, team).toBeDefined()
      expect(badge.color).toMatch(/^#[0-9a-f]{6}$/i)
      expect(badge.logo).toMatch(/^\/team-logos\/[a-z0-9-]+\.(png|webp)$/)
      const data = readFileSync(new NodeURL(`../../public${badge.logo}`, import.meta.url))
      expect(createHash('sha256').update(data).digest('hex')).toBe(badge.sha256)
    }
  })

  it('keeps older articles without tags usable', () => {
    const { container } = render(<ArticleTags />)
    expect(container).toBeEmptyDOMElement()
  })

  it('shows topic, country, and branded team badges without extra interactive controls', () => {
    const { container } = render(<ArticleTags tags={[
      { kind: 'topic', label: 'Basketball', parent: null },
      { kind: 'team', label: 'Toronto Raptors', parent: 'Basketball' },
      { kind: 'country', label: 'Canada', parent: null },
    ]} />)
    expect(screen.getByRole('list', { name: 'Article tags' })).toBeVisible()
    expect(screen.getByText('Basketball')).toBeVisible()
    const country = screen.getByText('Canada').closest('li')
    expect(country).toHaveClass('article-tag-country')
    expect(country.firstElementChild).toHaveTextContent('🇨🇦')
    expect(country.firstElementChild).toHaveAttribute('aria-hidden', 'true')
    const label = screen.getByText('Toronto Raptors')
    expect(label.closest('li').style.getPropertyValue('--tag-accent')).toMatch(/^#[0-9a-f]{6}$/i)
    const logo = container.querySelector('img')
    expect(logo).toHaveAttribute('src', '/team-logos/toronto-raptors.png')
    expect(logo).toHaveAttribute('alt', '')
    expect(logo).toHaveAttribute('width', '20')
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
  })

  it('keeps the full team name and reserved mark when a logo fails', () => {
    const { container } = render(<ArticleTags tags={[{ kind: 'team', label: 'Toronto Raptors', parent: 'Basketball' }]} />)
    fireEvent.error(container.querySelector('img'))
    expect(container.querySelector('img')).toBeNull()
    expect(screen.getByText('Toronto Raptors')).toBeVisible()
    expect(container.querySelector('.team-mark')).toHaveTextContent('TR')
  })

  it('uses a neutral text fallback for custom teams and renders labels as text', () => {
    const { container } = render(<ArticleTags tags={[
      { kind: 'team', label: 'Ottawa BlackJacks', parent: 'Basketball' },
      { kind: 'topic', label: '<script>unsafe</script>', parent: null },
    ]} />)
    expect(screen.getByText('Ottawa BlackJacks')).toBeVisible()
    expect(container.querySelector('img')).toBeNull()
    expect(container.querySelector('script')).toBeNull()
    expect(screen.getByText('<script>unsafe</script>')).toBeVisible()
  })
})
