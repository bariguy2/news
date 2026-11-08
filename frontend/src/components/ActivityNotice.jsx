import { useEffect, useRef, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { activityEnabled, activityId, forgetActivity, setActivityEnabled, trackActivity } from '../activity.js'

export default function ActivityNotice() {
  const location = useLocation()
  const [enabled, setEnabled] = useState(activityEnabled)
  const navigation = useRef({})
  useEffect(() => { if (!enabled) forgetActivity() }, [enabled])
  useEffect(() => {
    if (navigation.current.key !== location.key) {
      navigation.current = { key: location.key, id: activityId() }
    }
    trackActivity('navigation', { id: navigation.current.id })
  }, [location.key])
  useEffect(() => {
    const update = () => setEnabled(activityEnabled())
    window.addEventListener('storage', update)
    window.addEventListener('news-activity-change', update)
    return () => {
      window.removeEventListener('storage', update)
      window.removeEventListener('news-activity-change', update)
    }
  }, [])
  return <footer className="activity-notice">
    <details><summary>Activity privacy</summary>
      <p>This local service measures anonymous session activity and foreground summary viewing time.
        It does not prove reading. Details expire after 7 days; aggregates after 30 days.
        No names, IP addresses or article text are recorded in activity data.</p>
      <label><input type="checkbox" checked={enabled} onChange={(event) => setActivityEnabled(event.target.checked)} />
        Allow anonymous activity measurement in this browser</label>
      <p>Turning this off removes this session’s detailed activity when the service is reachable.
        Existing anonymous aggregates remain. Private browsing and other devices count separately.</p>
    </details>
  </footer>
}
