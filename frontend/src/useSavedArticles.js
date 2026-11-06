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

  async function toggle(article) {
    const { url } = article
    if (loading || inFlight.current.has(url)) return
    inFlight.current.add(url)
    setPending((previous) => ({ ...previous, [url]: true }))
    try {
      const saved = articles.some((item) => item.url === url)
      const result = saved ? await removeBookmark(url) : await saveBookmark(article)
      if (!active.current) return
      setArticles((previous) => saved
        ? previous.filter((item) => item.url !== url)
        : [result, ...previous.filter((item) => item.url !== result.url)])
      setError('')
    } catch {
      if (active.current) setError('Could not update saved articles. Please try again.')
    } finally {
      inFlight.current.delete(url)
      if (active.current) setPending((previous) => ({ ...previous, [url]: false }))
    }
  }

  return { articles, loading, pending, error, toggle }
}
