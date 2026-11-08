import { activityHeaders } from './activity.js'

const API_BASE = import.meta.env.VITE_API_BASE ?? 'http://localhost:8000'


export async function apiFetch(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, options)

  if (!response.ok) {
    throw new Error(`API request failed with status ${response.status}`)
  }

  return response.json()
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


export function getArticles(categories = [], search = '', filters = {}) {
  const query = new URLSearchParams({ limit: '50', sort: filters.sort ?? 'briefing' })
  if (categories.length > 0) {
    query.set('category', categories.join(','))
  }
  if (search.trim()) query.set('q', search.trim())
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
