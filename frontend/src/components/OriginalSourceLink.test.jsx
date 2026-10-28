import { act, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { markOriginalOpened } from '../api.js'
import OriginalSourceLink from './OriginalSourceLink.jsx'

vi.mock('../api.js', () => ({ markOriginalOpened: vi.fn() }))
const article = { id: 17, url: 'https://example.com/source', original_opened_at: null }
const status = { original_opened_at: '2026-10-27T12:00:00Z' }

describe('independent original-source opens', () => {
  beforeEach(() => { vi.resetAllMocks(); markOriginalOpened.mockResolvedValue(status) })

  it.each(['click', 'ctrl-click', 'meta-click', 'middle-click'])('records a %s without blocking the source link', async (kind) => {
    const onSaved = vi.fn()
    render(<OriginalSourceLink article={article} onSaved={onSaved}>Read original</OriginalSourceLink>)
    const link = screen.getByRole('link')
    expect(link).toHaveAttribute('href', article.url)
    expect(link).toHaveAttribute('target', '_blank')
    const event = new MouseEvent(kind === 'middle-click' ? 'auxclick' : 'click', {
      bubbles: true, cancelable: true, button: kind === 'middle-click' ? 1 : 0,
      ctrlKey: kind === 'ctrl-click', metaKey: kind === 'meta-click',
    })
    await act(async () => { fireEvent(link, event) })
    expect(event.defaultPrevented).toBe(false)
    expect(markOriginalOpened).toHaveBeenCalledExactlyOnceWith(article.id)
    expect(onSaved).toHaveBeenCalledExactlyOnceWith(article.id, status.original_opened_at)
  })

  it('ignores right clicks and already recorded opens', async () => {
    const onSaved = vi.fn()
    const view = render(<OriginalSourceLink article={article} onSaved={onSaved}>Read original</OriginalSourceLink>)
    fireEvent(screen.getByRole('link'), new MouseEvent('auxclick', { bubbles: true, button: 2 }))
    expect(markOriginalOpened).not.toHaveBeenCalled()
    view.rerender(<OriginalSourceLink article={{ ...article, ...status }} onSaved={onSaved}>Read original</OriginalSourceLink>)
    await act(async () => { fireEvent.click(screen.getByRole('link')) })
    expect(markOriginalOpened).not.toHaveBeenCalled()
  })

  it('offers a save retry without falsely marking success or reopening the source', async () => {
    markOriginalOpened.mockRejectedValueOnce(new Error('Offline'))
    const onSaved = vi.fn()
    render(<OriginalSourceLink article={article} onSaved={onSaved}>Read original</OriginalSourceLink>)
    await act(async () => { fireEvent.click(screen.getByRole('link')) })
    expect(screen.getByRole('alert')).toHaveTextContent('The source link still works')
    expect(onSaved).not.toHaveBeenCalled()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Retry saving original-open status' })) })
    expect(markOriginalOpened).toHaveBeenCalledTimes(2)
    expect(onSaved).toHaveBeenCalledExactlyOnceWith(article.id, status.original_opened_at)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('coalesces repeated clicks while saving and ignores results after unmount', async () => {
    let finish
    markOriginalOpened.mockImplementation(() => new Promise((resolve) => { finish = resolve }))
    const onSaved = vi.fn()
    const view = render(<OriginalSourceLink article={article} onSaved={onSaved}>Read original</OriginalSourceLink>)
    fireEvent.click(screen.getByRole('link'))
    fireEvent.click(screen.getByRole('link'))
    expect(markOriginalOpened).toHaveBeenCalledTimes(1)
    view.unmount()
    await act(async () => { finish(status) })
    expect(onSaved).not.toHaveBeenCalled()
  })
})
