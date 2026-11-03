import { useState } from 'react'

const STORAGE_KEY = 'news.savedArticles'

export default function useSavedArticles() {
  const [articles, setArticles] = useState(() => {
    try {
      const saved = JSON.parse(window.localStorage.getItem(STORAGE_KEY))
      return Array.isArray(saved) ? saved : []
    } catch {
      return []
    }
  })
  const [error, setError] = useState('')

  function toggle(article) {
    const { url, title, source } = article
    const next = articles.some((saved) => saved.url === url)
      ? articles.filter((saved) => saved.url !== url)
      : [{ url, title, source }, ...articles]
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next))
      setArticles(next)
      setError('')
    } catch {
      setError('Could not update your saved articles in this browser.')
    }
  }

  return { articles, error, toggle }
}
