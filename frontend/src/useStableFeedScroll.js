import { useLayoutEffect } from 'react'

const SCROLL_KEYS = new Set(['ArrowUp', 'ArrowDown', 'PageUp', 'PageDown', 'Home', 'End', ' '])

// Keep the first visible headline steady while live cards change height.
export default function useStableFeedScroll(listRef, enabled, viewKey) {
  useLayoutEffect(() => {
    const list = listRef.current
    if (!enabled || !list || typeof ResizeObserver === 'undefined' || typeof MutationObserver === 'undefined') return
    let active = true
    let anchor = null
    let interacting = false
    let pointerDown = false
    let idleTimer
    const observed = new Set()
    const previousOverflowAnchor = list.style.overflowAnchor
    // Avoid applying our adjustment on top of the browser's native anchoring.
    list.style.overflowAnchor = 'none'

    function cards() { return [...list.querySelectorAll('[data-article-id]')] }

    function capture() {
      if (!active) return
      const card = window.scrollY > 0 && cards().find((element) => {
        const rect = element.getBoundingClientRect()
        return rect.bottom > 0 && rect.top < window.innerHeight
      })
      anchor = card ? { id: card.dataset.articleId,
        offset: (card.querySelector('h2') ?? card).getBoundingClientRect().top,
        scrollY: window.scrollY, width: window.innerWidth, height: window.innerHeight } : null
    }

    function stabilize() {
      if (!active) return
      if (!anchor || interacting || pointerDown || anchor.width !== window.innerWidth
        || anchor.height !== window.innerHeight || Math.abs(anchor.scrollY - window.scrollY) > 1) {
        capture()
        return
      }
      const card = cards().find((element) => element.dataset.articleId === anchor.id)
      if (card) {
        const delta = (card.querySelector('h2') ?? card).getBoundingClientRect().top - anchor.offset
        if (Math.abs(delta) > 0.5) window.scrollTo({ top: Math.max(0, window.scrollY + delta),
          left: window.scrollX, behavior: 'instant' })
      }
      capture()
    }

    function userInput(event) {
      if (event?.type === 'keydown' && !SCROLL_KEYS.has(event.key)) return
      interacting = true
      window.clearTimeout(idleTimer)
      idleTimer = window.setTimeout(() => { interacting = false; capture() }, 200)
    }
    function onScroll() { capture(); if (interacting) userInput() }
    function onResize() { userInput(); capture() }
    function onPointerDown() { pointerDown = true; userInput() }
    function onPointerUp() { pointerDown = false; userInput() }

    const resize = new ResizeObserver(stabilize)
    function observeCards() {
      const current = new Set(cards())
      for (const card of observed) if (!current.has(card)) { resize.unobserve(card); observed.delete(card) }
      for (const card of current) if (!observed.has(card)) { resize.observe(card, { box: 'border-box' }); observed.add(card) }
    }
    const mutations = new MutationObserver(() => { if (active) { observeCards(); stabilize() } })
    observeCards()
    resize.observe(list, { box: 'border-box' })
    mutations.observe(list, { childList: true, subtree: true })
    capture()

    const listeners = [['scroll', onScroll], ['resize', onResize], ['wheel', userInput],
      ['keydown', userInput], ['pointerdown', onPointerDown], ['pointerup', onPointerUp], ['pointercancel', onPointerUp]]
    for (const [name, listener] of listeners) window.addEventListener(name, listener, { passive: true })
    return () => {
      active = false
      resize.disconnect()
      mutations.disconnect()
      window.clearTimeout(idleTimer)
      for (const [name, listener] of listeners) window.removeEventListener(name, listener)
      list.style.overflowAnchor = previousOverflowAnchor
    }
  }, [listRef, enabled, viewKey])
}
