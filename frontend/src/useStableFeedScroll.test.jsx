import { act, fireEvent, render } from '@testing-library/react'
import { useRef } from 'react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import useStableFeedScroll from './useStableFeedScroll.js'

let resizeCallback
let resizeObserver
let aboveHeight

function FeedLayout({ missing = false, viewKey = '' }) {
  const list = useRef(null)
  useStableFeedScroll(list, true, viewKey)
  return <section ref={list} data-testid="list">
    <article data-article-id="1"><h2>Above</h2></article>
    {!missing && <article data-article-id="2"><h2>Reading</h2></article>}
    <article data-article-id="3"><h2>Below</h2></article>
  </section>
}

beforeEach(() => {
  vi.useFakeTimers()
  aboveHeight = 300
  vi.stubGlobal('scrollY', 300)
  vi.stubGlobal('scrollX', 0)
  vi.stubGlobal('ResizeObserver', class {
    constructor(callback) {
      resizeCallback = callback
      this.observe = vi.fn()
      this.unobserve = vi.fn()
      this.disconnect = vi.fn()
      resizeObserver = this
    }
  })
  vi.spyOn(window, 'scrollTo').mockImplementation(({ top }) => { vi.stubGlobal('scrollY', top) })
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function () {
    const id = this.closest('[data-article-id]')?.dataset.articleId
    const documentTop = id === '1' ? 0 : (id === '2' ? 350 : 650) + aboveHeight - 300
    return new DOMRect(0, documentTop + (this.tagName === 'H2' ? 20 : 0) - window.scrollY,
      300, this.tagName === 'H2' ? 30 : id === '1' ? aboveHeight : 180)
  })
})

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); vi.useRealTimers() })

it('keeps the visible headline steady when cards above grow or shrink without double adjustment', () => {
  render(<FeedLayout />)
  act(() => { aboveHeight = 380; resizeCallback() })
  expect(window.scrollTo).toHaveBeenLastCalledWith({ top: 380, left: 0, behavior: 'instant' })
  act(() => { aboveHeight = 250; resizeCallback() })
  expect(window.scrollTo).toHaveBeenLastCalledWith({ top: 250, left: 0, behavior: 'instant' })
  act(() => resizeCallback())
  expect(window.scrollTo).toHaveBeenCalledTimes(2)
})

it('respects user scrolling and resumes from the new position without a delayed jump', () => {
  render(<FeedLayout />)
  fireEvent.wheel(window)
  vi.stubGlobal('scrollY', 400)
  fireEvent.scroll(window)
  act(() => { aboveHeight = 380; resizeCallback() })
  expect(window.scrollTo).not.toHaveBeenCalled()
  act(() => vi.advanceTimersByTime(220))
  expect(window.scrollTo).not.toHaveBeenCalled()
  act(() => { aboveHeight = 400; resizeCallback() })
  expect(window.scrollTo).toHaveBeenLastCalledWith({ top: 420, left: 0, behavior: 'instant' })
})

it('does not move the top of the feed or restore an old offset during resizing', () => {
  render(<FeedLayout />)
  fireEvent.resize(window)
  act(() => { aboveHeight = 380; resizeCallback() })
  expect(window.scrollTo).not.toHaveBeenCalled()
  act(() => vi.advanceTimersByTime(220))
  vi.stubGlobal('scrollY', 0)
  fireEvent.scroll(window)
  act(() => { aboveHeight = 450; resizeCallback() })
  expect(window.scrollTo).not.toHaveBeenCalled()
})

it('handles a removed anchor and cleans up observers, input timers and late callbacks', async () => {
  const view = render(<FeedLayout />)
  view.rerender(<FeedLayout missing />)
  await act(async () => {})
  expect(window.scrollTo).not.toHaveBeenCalled()
  expect(resizeObserver.unobserve).toHaveBeenCalled()
  fireEvent.pointerDown(window)
  const callback = resizeCallback
  view.unmount()
  expect(resizeObserver.disconnect).toHaveBeenCalled()
  expect(vi.getTimerCount()).toBe(0)
  act(() => { aboveHeight = 450; callback() })
  expect(window.scrollTo).not.toHaveBeenCalled()
})

it('leaves native anchoring available when resize observation is unavailable', () => {
  vi.stubGlobal('ResizeObserver', undefined)
  const { getByTestId } = render(<FeedLayout />)
  expect(getByTestId('list').style.overflowAnchor).not.toBe('none')
  expect(window.scrollTo).not.toHaveBeenCalled()
})
