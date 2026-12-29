import { useEffect, useRef, useState } from 'react'
import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { getPreferences } from './api.js'
import Detail from './pages/Detail.jsx'
import Feed from './pages/Feed.jsx'
import Onboarding from './pages/Onboarding.jsx'
import Profile from './pages/Profile.jsx'
import { CalendarProvider, ConnectedServices } from './components/CalendarFollowUp.jsx'
import NewsLoading from './components/NewsLoading.jsx'
import Dashboard from './pages/Dashboard.jsx'
import ActivityNotice from './components/ActivityNotice.jsx'
import SignIn from './pages/SignIn.jsx'
import { authClient, useAuth } from './auth.js'


function App() {
  const location = useLocation()
  if (location.pathname === '/admin') return <Dashboard />
  return <ReaderApp />
}

function ReaderApp() {
  const auth = useAuth()
  if (auth.loading) return <main className="feed-page"><NewsLoading /></main>
  if (authClient && !auth.session) return <SignIn initialError={auth.error} />
  if (authClient && window.location.pathname === '/reset-password') return <SignIn recovery />
  return (
    <>
      <SignedInApp key={auth.session?.user.id ?? 'local'} user={auth.session?.user} />
      <ActivityNotice />
    </>
  )
}

function SignedInApp({ user }) {
  const [preferences, setPreferences] = useState(null)
  const [error, setError] = useState('')
  const [reloadKey, setReloadKey] = useState(0)
  const feedView = useRef({ search: '', position: null })

  useEffect(() => {
    const previous = window.history.scrollRestoration
    window.history.scrollRestoration = 'manual'
    return () => { window.history.scrollRestoration = previous }
  }, [])

  useEffect(() => {
    let active = true
    setError('')

    getPreferences()
      .then((result) => {
        if (active) setPreferences(result)
      })
      .catch(() => {
        if (active) setError('Could not connect to the news service.')
      })

    return () => {
      active = false
    }
  }, [reloadKey])

  if (error) {
    return (
      <main className="status-page">
        <p className="eyebrow">Local news</p>
        <h1>Service unavailable</h1>
        <p>{error}</p>
        <button type="button" className="primary-button" onClick={() => setReloadKey((key) => key + 1)}>
          Try again
        </button>
      </main>
    )
  }

  if (!preferences) {
    return (
      <main className="feed-page">
        <NewsLoading />
      </main>
    )
  }

  const defaultRoute = preferences.onboarded ? '/feed' : '/onboarding'

  return (
    <CalendarProvider reader={user?.id ?? 'local'}>
    <Routes>
      {preferences.onboarded && <Route path="/profile/services" element={<ConnectedServices />} />}
      <Route path="/" element={<Navigate to={defaultRoute} replace />} />
      <Route
        path="/onboarding"
        element={preferences.onboarded
          ? <Navigate to="/feed" replace />
          : <Onboarding onComplete={setPreferences} />}
      />
      <Route
        path="/feed"
        element={preferences.onboarded ? <Feed savedView={feedView} user={user} /> : <Navigate to="/onboarding" replace />}
      />
      {preferences.onboarded && ['interests', 'settings'].map((mode) => (
        <Route key={mode} path={`/profile/${mode}`} element={
          <Onboarding key={mode} mode={mode} initial={preferences} user={user} onComplete={setPreferences} />
        } />
      ))}
      <Route
        path="/profile"
        element={preferences.onboarded ? <Profile user={user} /> : <Navigate to="/onboarding" replace />}
      />
      <Route
        path="/article/:id"
        element={preferences.onboarded ? <Detail /> : <Navigate to="/onboarding" replace />}
      />
      <Route path="*" element={<Navigate to={defaultRoute} replace />} />
    </Routes>
    </CalendarProvider>
  )
}


export default App
