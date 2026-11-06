import { createClient } from '@supabase/supabase-js'
import { useEffect, useState } from 'react'

const url = import.meta.env.MODE === 'test' ? '' : import.meta.env.VITE_SUPABASE_URL
const key = import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY
export const authClient = url && key ? createClient(url, key) : null

export function useAuth() {
  const [state, setState] = useState({ loading: Boolean(authClient), session: null, error: '' })
  useEffect(() => {
    if (!authClient) return
    let active = true
    let receivedEvent = false
    const { data: { subscription } } = authClient.auth.onAuthStateChange((event, session) => {
      receivedEvent = true
      if (!active) return
      if (event === 'PASSWORD_RECOVERY') window.history.replaceState(null, '', '/reset-password')
      setState({ loading: false, session, error: '' })
    })
    authClient.auth.getSession().then(({ data, error }) => {
      if (active && !receivedEvent) setState({
        loading: false, session: data.session, error: error ? 'Could not restore your sign-in. Please sign in again.' : '',
      })
    }).catch(() => {
      if (active) setState({ loading: false, session: null, error: 'Could not restore your sign-in.' })
    })
    return () => { active = false; subscription.unsubscribe() }
  }, [])
  return state
}
