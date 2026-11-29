import { act, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import useSavedArticles from './useSavedArticles.js'
import { getBookmarks, removeBookmark, saveBookmark } from './api.js'

vi.mock('./api.js', () => ({ getBookmarks: vi.fn(), saveBookmark: vi.fn(), removeBookmark: vi.fn() }))

const article = { url: 'https://example.com/story', title: 'A story', source: 'Publisher' }

function BookmarkHarness() {
  const saved = useSavedArticles()
  return (
    <>
      <button disabled={saved.loading || saved.pending[article.url]} onClick={() => saved.toggle(article)}>Toggle</button>
      <p>Saved count {saved.articles.length}</p>
      {saved.error && <p role="alert">{saved.error}</p>}
    </>
  )
}

describe('database bookmarks', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    getBookmarks.mockResolvedValue([])
  })

  it('waits for server confirmation and preserves the saved state through failed removal', async () => {
    let finishSave
    saveBookmark.mockImplementation(() => new Promise((resolve) => { finishSave = resolve }))
    removeBookmark.mockRejectedValueOnce(new Error('offline')).mockResolvedValue({ status: 'removed' })
    render(<BookmarkHarness />)
    await act(async () => {})
    fireEvent.click(screen.getByRole('button'))
    expect(screen.getByRole('button')).toBeDisabled()
    expect(screen.getByText('Saved count 0')).toBeVisible()
    await act(async () => finishSave({ ...article, saved_at: '2026-11-04' }))
    expect(screen.getByText('Saved count 1')).toBeVisible()
    await act(async () => fireEvent.click(screen.getByRole('button')))
    expect(screen.getByRole('alert')).toBeVisible()
    expect(screen.getByText('Saved count 1')).toBeVisible()
    await act(async () => fireEvent.click(screen.getByRole('button')))
    expect(screen.getByText('Saved count 0')).toBeVisible()
  })

  it('loads account bookmarks from the API without importing another browser user’s bookmarks', async () => {
    getBookmarks.mockResolvedValue([{ ...article, saved_at: '2026-11-04' }])
    const view = render(<BookmarkHarness />)
    await act(async () => {})
    expect(screen.getByText('Saved count 1')).toBeVisible()
    expect(saveBookmark).not.toHaveBeenCalled()
    view.unmount()
    getBookmarks.mockResolvedValue([])
    render(<BookmarkHarness />)
    await act(async () => {})
    expect(screen.getByText('Saved count 0')).toBeVisible()
  })
})
