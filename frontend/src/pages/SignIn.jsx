import { useId, useState } from 'react'
import { authClient } from '../auth.js'

export default function SignIn({ recovery = false, initialError = '' }) {
  const passwordHintId = useId()
  const [mode, setMode] = useState(recovery ? 'reset' : 'login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState(initialError)

  async function submit(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    setMessage('')
    try {
      let result
      const redirectTo = window.location.origin + '/reset-password'
      if (mode === 'signup') {
        result = await authClient.auth.signUp({ email, password,
          options: { emailRedirectTo: window.location.origin } })
      } else if (mode === 'forgot') {
        result = await authClient.auth.resetPasswordForEmail(email, { redirectTo })
      } else if (mode === 'reset') {
        result = await authClient.auth.updateUser({ password })
      } else {
        result = await authClient.auth.signInWithPassword({ email, password })
      }
      if (result.error) throw result.error
      setPassword('')
      if (mode === 'signup') setMessage('Check your email to confirm your account, then sign in.')
      if (mode === 'forgot') setMessage('If this email can receive a reset link, you’ll receive one shortly.')
      if (mode === 'reset') {
        window.location.assign('/')
        return
      }
    } catch (failure) {
      setError(failure.message || 'Could not complete this request. Please try again.')
    } finally {
      setBusy(false)
    }
  }

  function changeMode(next) {
    setMode(next)
    setPassword('')
    setError('')
    setMessage('')
  }

  const headings = { login: 'Welcome back', signup: 'Create your account', forgot: 'Reset your password', reset: 'Choose a new password' }
  return (
    <main className="status-page auth-page">
      <p className="eyebrow">Your news, your interests</p>
      <h1>{headings[mode]}</h1>
      <form className="auth-form" onSubmit={submit}>
        {mode !== 'reset' && <label>Email
          <input type="email" required autoComplete="email" maxLength={254}
            value={email} onChange={(event) => setEmail(event.target.value)} />
        </label>}
        {mode !== 'forgot' && <div className="auth-password">
          <label>Password
            <input type="password" required minLength={mode === 'login' ? 1 : 12} maxLength={128}
              autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              aria-describedby={mode === 'login' ? undefined : passwordHintId}
              value={password} onChange={(event) => setPassword(event.target.value)} />
          </label>
          {mode !== 'login' && <small id={passwordHintId}>Use at least 12 characters.</small>}
        </div>}
        {error && <p role="alert">{error}</p>}
        {message && <p role="status">{message}</p>}
        <button className="primary-button" disabled={busy} type="submit">
          {busy ? 'Please wait…' : mode === 'login' ? 'Sign in' : mode === 'signup' ? 'Create account' : 'Reset password'}
        </button>
      </form>
      {mode !== 'reset' && <div className="auth-actions">
        <button className="secondary-button" disabled={busy} onClick={() => changeMode(mode === 'login' ? 'signup' : 'login')}>
          {mode === 'login' ? 'Create account' : 'Back to sign in'}
        </button>
        {mode === 'login' && <button className="secondary-button" disabled={busy} onClick={() => changeMode('forgot')}>
          Forgot password?
        </button>}
      </div>}
    </main>
  )
}
