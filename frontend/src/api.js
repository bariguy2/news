import { activityHeaders } from './activity.js'
import { authClient } from './auth.js'

const API_BASE = import.meta.env.VITE_API_BASE ?? 'http://localhost:8000'


export async function apiFetch(path, options = {}) {
  const headers = new Headers(options.headers)
  if (authClient) {
    const { data, error } = await authClient.auth.getSession()
    if (error || !data.session) throw new Error('Sign in to continue')
    headers.set('Authorization', `Bearer ${data.session.access_token}`)
  }
  const response = await fetch(`${API_BASE}${path}`, { ...options, headers })

  if (!response.ok) {
    if (response.status === 401 && authClient) {
      await authClient.auth.signOut({ scope: 'local' })
    }
    const dailyLimit = path === '/api/chat' && response.status === 429 &&
      (await response.json().catch(() => null))?.detail === 'chat_daily_limit'
    throw Object.assign(new Error(`API request failed with status ${response.status}`), { status: response.status, dailyLimit })
  }

  return response.json()
}

export function sendChat(message, history, signal, selectedDay) {
  return apiFetch('/api/chat', {
    method: 'POST', signal, headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, selected_day: selectedDay || undefined,
      history: history.slice(-6).map(({ question, answer }) => ({ question, answer })) }),
  })
}

export function getBookmarks() {
  return apiFetch('/api/bookmarks')
}

export function saveBookmark({ url, title, source }) {
  return apiFetch('/api/bookmarks', { method: 'PUT', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ url, title, source }) })
}

export function removeBookmark(url) {
  return apiFetch('/api/bookmarks?' + new URLSearchParams({ url }), { method: 'DELETE' })
}


export function getPreferences() {
  return apiFetch('/api/preferences')
}


export function updatePreferences(selectedCategories, focusedInterests = {}, summaryStyle) {
  return apiFetch('/api/preferences', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ selected_categories: selectedCategories, focused_interests: focusedInterests, summary_style: summaryStyle }),
  })
}


export function getCategories() {
  return apiFetch('/api/categories')
}


export function getCollectionStatus() {
  return apiFetch('/api/collection-status')
}

export function getPublishers() {
  return apiFetch('/api/publishers')
}

export function getArchiveStatus(day, publisher) {
  return apiFetch(archivePath(day, publisher))
}

export function requestArchive(day, publisher) {
  return apiFetch(archivePath(day, publisher), { method: 'POST' })
}

function archivePath(day, publisher) {
  const path = '/api/archive/' + encodeURIComponent(day)
  return publisher ? path + '?' + new URLSearchParams({ publisher }) : path
}

export function getCalendarProgress(search, publisher) {
  const query = new URLSearchParams()
  if (search.trim()) query.set('q', search.trim())
  if (publisher) query.set('publisher', publisher)
  return apiFetch('/api/calendar?' + query)
}

export function getArticles(categories = [], search = '', filters = {}) {
  const query = new URLSearchParams({ limit: '50', sort: filters.sort ?? 'briefing' })
  if (categories.length > 0) {
    query.set('category', categories.join(','))
  }
  if (search.trim()) query.set('q', search.trim())
  if (filters.reading) query.set('reading', filters.reading)
  if (filters.limit) query.set('limit', String(filters.limit))
  if (filters.publisher) query.set('publisher', filters.publisher)
  if (filters.publishedOn) query.set('published_on', filters.publishedOn)
  if (filters.publishedFrom) query.set('published_from', filters.publishedFrom)
  if (filters.publishedTo) query.set('published_to', filters.publishedTo)
  return apiFetch(`/api/articles?${query}`)
}


export function getArticle(articleId) {
  return apiFetch(`/api/articles/${articleId}`)
}


export function requestSummary(articleId) {
  return apiFetch(`/api/articles/${articleId}/summarize`, {
    method: 'POST', credentials: 'include', headers: activityHeaders(),
  })
}


export function markArticleRead(articleId) {
  return apiFetch(`/api/articles/${articleId}/read`, { method: 'POST', keepalive: true })
}


export function markOriginalOpened(articleId) {
  return apiFetch(`/api/articles/${articleId}/original-opened`, { method: 'POST', keepalive: true })
}


export function getArticleProgress(articleId) {
  return apiFetch(`/api/articles/${articleId}/progress`)
}
