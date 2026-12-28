import { useRef, useState } from 'react'
import ArchiveLookup from './ArchiveLookup.jsx'

const MONTH = new Intl.DateTimeFormat('en', { month: 'long', year: 'numeric', timeZone: 'UTC' })
const DAY = new Intl.DateTimeFormat('en', { dateStyle: 'full', timeZone: 'UTC' })
const WEEKDAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']
const DAY_OFFSETS = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }

export function formatPublicationDay(day) {
  const date = new Date(day + 'T00:00:00Z')
  return Number.isNaN(date.getTime()) ? day : DAY.format(date)
}

export default function ArticleCalendar({ selectedDay, hasDateRange, open, onToggle, onSelect,
  publisher, hasArticles, onArchiveRefresh }) {
  const today = new Date().toISOString().slice(0, 10)
  const anchor = /^\d{4}-\d{2}-\d{2}$/.test(selectedDay) && selectedDay >= '0001-01-01'
    ? selectedDay : today
  const [browsing, setBrowsing] = useState(null)
  const [focusedDate, setFocusedDate] = useState('')
  const daysRef = useRef(null)
  const month = browsing?.anchor === anchor ? browsing.month : anchor.slice(0, 7)
  const first = new Date(month + '-01T00:00:00Z')
  const end = new Date(first)
  end.setUTCMonth(end.getUTCMonth() + 1, 0)
  const numberOfDays = end.getUTCDate()
  const tabDate = [focusedDate, selectedDay, today].find((date) => date.startsWith(month + '-')) || month + '-01'

  function moveMonth(offset) {
    const next = new Date(first)
    next.setUTCMonth(next.getUTCMonth() + offset)
    setBrowsing({ anchor, month: next.toISOString().slice(0, 7) })
  }

  function selectDate(date) {
    setBrowsing(null)
    onSelect(date)
  }

  function moveFocus(event, day) {
    const offset = DAY_OFFSETS[event.key]
    if (offset === undefined) return
    event.preventDefault()
    const next = Math.min(numberOfDays, Math.max(1, day + offset))
    daysRef.current.querySelector(`[data-day="${next}"]`)?.focus()
  }

  return (
    <details className="article-calendar" open={open} onToggle={(event) => onToggle(event.currentTarget.open)}>
      <summary>
        <span>Article calendar</span>
        <span className="article-calendar-selection">
          {selectedDay ? formatPublicationDay(selectedDay) : hasDateRange ? 'Date range active' : 'All dates'}
        </span>
      </summary>
      {open && <div className="article-calendar-panel">
        <div className="article-calendar-toolbar">
          <button type="button" className="secondary-button article-calendar-arrow" aria-label="Previous month"
            disabled={month === '0001-01'} onClick={() => moveMonth(-1)}>‹</button>
          <h2 aria-live="polite">{MONTH.format(first)}</h2>
          <button type="button" className="secondary-button article-calendar-arrow" aria-label="Next month"
            disabled={month === '9999-12'} onClick={() => moveMonth(1)}>›</button>
        </div>
        <div className="article-calendar-days" role="group" aria-label="Publication dates in UTC" ref={daysRef}>
          {WEEKDAYS.map((day) => <span key={day} aria-hidden="true">{day.slice(0, 2)}</span>)}
          {Array.from({ length: first.getUTCDay() }, (_, index) => <span key={index} aria-hidden="true" />)}
          {Array.from({ length: numberOfDays }, (_, index) => {
            const day = index + 1
            const date = month + '-' + String(day).padStart(2, '0')
            return (
              <button key={date} type="button" className="article-calendar-day" data-day={day}
                aria-label={formatPublicationDay(date)} aria-pressed={date === selectedDay}
                aria-current={date === today ? 'date' : undefined} tabIndex={date === tabDate ? 0 : -1}
                onFocus={() => setFocusedDate(date)} onKeyDown={(event) => moveFocus(event, day)}
                onClick={() => selectDate(date)}>
                {day}
              </button>
            )
          })}
        </div>
        <div className="article-calendar-actions">
          <button type="button" className="secondary-button" onClick={() => selectDate(today)}>Today</button>
          <button type="button" className="secondary-button" onClick={() => selectDate('')}>All dates</button>
        </div>
        <p className="article-calendar-note">Publication dates use UTC.</p>
        {selectedDay && selectedDay < today && <ArchiveLookup key={JSON.stringify([selectedDay, publisher])}
          day={selectedDay} publisher={publisher} hasArticles={hasArticles} onRefresh={onArchiveRefresh} />}
      </div>}
    </details>
  )
}
