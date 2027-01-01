import { useEffect, useRef, useState } from 'react'
import { getBookmarks, removeBookmark, saveBookmark } from './api.js'

export default function useSavedArticles() {
  const [articles, setArticles] = useState([])
  const [loading, setLoading] = useState(true)
  const [pending, setPending] = useState({})
  const [error, setError] = useState('')
  const active = useRef(false)
  const inFlight = useRef(new Set())

  useEffect(() => {
    let current = true
    active.current = true
    async function load() {
      try {
        const saved = await getBookmarks()
        if (current) setArticles(saved)
      } catch {
        if (current) setError('Could not load saved articles. Reload to try again.')
      } finally {
        if (current) setLoading(false)
      }
    }
    load()
    return () => { current = false; active.current = false }
  }, [])

  async function setSaved(article, desired) {
    const { url } = article
    if (loading || inFlight.current.has(url)) return false
    const saved = articles.some((item) => item.url === url)
    if (saved === desired) return true
    inFlight.current.add(url)
    setPending((previous) => ({ ...previous, [url]: true }))
    try {
      const result = desired ? await saveBookmark(article) : await removeBookmark(url)
      if (!active.current) return
      setArticles((previous) => saved
        ? previous.filter((item) => item.url !== url)
        : [result, ...previous.filter((item) => item.url !== result.url)])
      setError('')
      return true
    } catch {
      if (active.current) setError('Could not update saved articles. Please try again.')
      return false
    } finally {
      inFlight.current.delete(url)
      if (active.current) setPending((previous) => ({ ...previous, [url]: false }))
    }
  }

  function toggle(article) {
    return setSaved(article, !articles.some((item) => item.url === article.url))
  }

  return { articles, loading, pending, error, toggle, setSaved }
}
