const scope = 'https://www.googleapis.com/auth/calendar.app.created'
const emailScope = 'https://www.googleapis.com/auth/userinfo.email'
export const clientId = import.meta.env.VITE_GOOGLE_CLIENT_ID

export function authorize() {
  const oauth = window.google.accounts.oauth2
  return new Promise((resolve, reject) => {
    oauth.initTokenClient({
      client_id: clientId,
      scope: `openid ${emailScope} ${scope}`,
      include_granted_scopes: false,
      error_callback: reject,
      callback: (grant) => {
        if (grant.error || !oauth.hasGrantedAllScopes(grant, scope, emailScope)) return reject()
        resolve({ token: grant.access_token, expires: Date.now() + Number(grant.expires_in) * 1000 })
      },
    }).requestAccessToken({ prompt: 'select_account' })
  })
}

async function request(connection, path, data) {
  if (!(connection.expires > Date.now())) throw Object.assign(new Error(), { status: 401 })
  const response = await fetch('https://www.googleapis.com/' + path, {
    headers: { Authorization: 'Bearer ' + connection.token, 'Content-Type': 'application/json' },
    method: data ? 'POST' : 'GET',
    body: JSON.stringify(data),
    signal: AbortSignal.timeout(15000),
  })
  if (!response.ok) throw Object.assign(new Error(), { status: response.status })
  return response.json()
}

export async function identify(grant, reader) {
  const { id, email } = await request(grant, 'oauth2/v2/userinfo')
  if (!id || !email) throw new Error()
  const key = `news.calendar:${clientId}:${reader}:${id}`
  return { ...grant, email, key, calendar: localStorage.getItem(key) }
}

export function followUp(article, start) {
  return {
    summary: 'Follow up: ' + article.title,
    description: article.source + '\n' + article.url,
    start: { dateTime: start.toISOString() },
    end: { dateTime: new Date(start.getTime() + 15 * 60000).toISOString() },
    reminders: { useDefault: false, overrides: [{ method: 'popup', minutes: 10 }] },
  }
}

export function draftUrl(event) {
  const stamp = ({ dateTime }) => dateTime.replace(/[-:]/g, '').replace(/\.\d+Z$/, 'Z')
  return 'https://calendar.google.com/calendar/render?' + new URLSearchParams({
    action: 'TEMPLATE', text: event.summary, details: event.description,
    dates: stamp(event.start) + '/' + stamp(event.end),
  })
}

export async function schedule(connection, event) {
  const path = 'calendar/v3/calendars'
  // Serialize first use across article cards in this tab.
  if (!connection.calendar) {
    connection.creating ??= request(connection, path, { summary: 'News Follow-ups' })
    try {
      const { id } = await connection.creating
      if (!id) throw new Error()
      connection.calendar = id
      localStorage.setItem(connection.key, id)
    } finally {
      connection.creating = null
    }
  }
  try {
    const result = await request(connection, path + '/' + encodeURIComponent(connection.calendar) + '/events', event)
    if (!result.id) throw new Error()
    return result
  } catch (error) {
    if (error.status === 404) {
      connection.calendar = null
      localStorage.removeItem(connection.key)
    }
    throw error
  }
}
