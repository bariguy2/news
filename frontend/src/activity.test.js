import { describe, expect, it, vi } from 'vitest'
import { startViewing } from './activity.js'

function fixture() {
  let time = 0
  let focused = true
  let allowed = true
  let tick
  const doc = Object.assign(new EventTarget(), { hidden: false, hasFocus: () => focused })
  const win = Object.assign(new EventTarget(), { setInterval: vi.fn((callback) => { tick = callback; return 1 }), clearInterval: vi.fn() })
  const emit = vi.fn()
  const stop = startViewing({ articleId: 7, versionId: 'version-7', viewId: 'view-7' }, {
    document: doc, window: win, clock: () => time, emit, enabled: () => allowed,
  })
  return { doc, win, emit, stop, advance: (ms) => { time += ms }, tick: () => tick(),
    focus: (value) => { focused = value; win.dispatchEvent(new Event(value ? 'focus' : 'blur')) },
    allow: (value) => { allowed = value; win.dispatchEvent(new Event('news-activity-change')) },
    total: () => emit.mock.calls.filter(([kind]) => kind === 'view_time').reduce((n, [, event]) => n + event.milliseconds, 0) }
}

describe('foreground summary viewing time', () => {
  it('counts foreground intervals and excludes hidden and unfocused intervals', () => {
    const f = fixture()
    expect(f.emit).toHaveBeenCalledWith('summary_open', { id: 'view-7', view_id: 'view-7', article_id: 7, version_id: 'version-7' })
    f.advance(10000); f.tick()
    f.advance(2000); f.doc.hidden = true; f.doc.dispatchEvent(new Event('visibilitychange'))
    f.advance(60000); f.tick()
    f.doc.hidden = false; f.doc.dispatchEvent(new Event('visibilitychange'))
    f.advance(5000); f.focus(false)
    f.advance(60000); f.tick()
    f.focus(true); f.advance(3000); f.stop()
    expect(f.total()).toBe(20000)
    expect(f.win.clearInterval).toHaveBeenCalledWith(1)
  })

  it('does not turn a sleeping browser into hours of reading', () => {
    const f = fixture()
    f.advance(3600000); f.tick()
    expect(f.total()).toBe(0)
    f.advance(10000); f.tick()
    expect(f.total()).toBe(10000)
    f.stop()
  })

  it('honors opt-out immediately and removes its listeners on unmount', () => {
    const f = fixture()
    f.allow(false); f.advance(10000); f.tick()
    expect(f.total()).toBe(0)
    f.stop()
    const calls = f.emit.mock.calls.length
    f.win.dispatchEvent(new Event('focus'))
    f.doc.dispatchEvent(new Event('visibilitychange'))
    expect(f.emit.mock.calls).toHaveLength(calls)
  })
})
