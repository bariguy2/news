import { useEffect, useId, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { authClient } from '../auth.js'

export default function ProfileDropdown({ user }) {
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const optionsId = useId()
  const dropdownRef = useRef(null)
  const triggerRef = useRef(null)

  async function signOut() {
    setBusy(true)
    setError('')
    try {
      const result = await authClient.auth.signOut({ scope: 'local' })
      if (result.error) throw result.error
    } catch {
      setError('Could not sign out. Please try again.')
      setBusy(false)
    }
  }

  useEffect(() => {
    if (!open) return

    function dismissOutside(event) {
      if (!dropdownRef.current?.contains(event.target)) setOpen(false)
    }

    document.addEventListener('pointerdown', dismissOutside, true)
    return () => document.removeEventListener('pointerdown', dismissOutside, true)
  }, [open])

  function handleBlur(event) {
    if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) setOpen(false)
  }

  function handleKeyDown(event) {
    if (event.key !== 'Escape' || !open) return
    event.preventDefault()
    setOpen(false)
    triggerRef.current?.focus()
  }

  return (
    <div className="profile-dropdown" ref={dropdownRef} onBlur={handleBlur} onKeyDown={handleKeyDown}>
      <button type="button" className="profile-button" ref={triggerRef} aria-label="Profile" title="Profile"
        aria-expanded={open} aria-controls={optionsId} onClick={() => setOpen((current) => !current)}>
        <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor"
          strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
          <circle cx="12" cy="8" r="3.5" />
          <path d="M5 20a7 7 0 0 1 14 0" />
        </svg>
      </button>
      <nav className="profile-dropdown-options" id={optionsId} aria-label="Profile options" hidden={!open}>
        <ul>
          <li><Link to="/profile" onClick={() => setOpen(false)}>Saved Articles</Link></li>
          <li><Link to="/profile/interests">Manage Interests</Link></li>
          <li><Link to="/profile/settings">Settings</Link></li>
          <li>
            <details>
              <summary>Connected Services</summary>
              <p>Gmail and Google Calendar connections are planned. Neither is available yet.</p>
            </details>
          </li>
          {user && <li>
            <button type="button" disabled={busy} onClick={signOut}>{busy ? 'Signing out…' : 'Sign Out'}</button>
            {error && <p role="alert">{error}</p>}
          </li>}
        </ul>
      </nav>
    </div>
  )
}
