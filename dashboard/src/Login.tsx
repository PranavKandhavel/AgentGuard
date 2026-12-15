import { useState, type FormEvent } from 'react'
import { ApiError, listApprovals } from './api'

type Props = {
  onLogin: (adminKey: string) => void
}

// Paste the admin key. It is checked with one real API call before we accept it.
export function Login({ onLogin }: Props) {
  const [key, setKey] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [checking, setChecking] = useState(false)

  async function handleSubmit(event: FormEvent) {
    event.preventDefault() // stop the browser's default "reload the page" on submit
    setChecking(true)
    setError(null)
    try {
      await listApprovals(key, 'pending')
      onLogin(key)
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) setError('Wrong admin key.')
      // Phase 8: 10 bad keys a minute from one IP locks that IP out.
      else if (e instanceof ApiError && e.status === 429) setError('Too many failed tries. Wait a minute.')
      else setError(e instanceof Error ? e.message : 'Login failed.')
    } finally {
      setChecking(false)
    }
  }

  return (
    <form className="login" onSubmit={handleSubmit}>
      <h1>AgentGuard</h1>
      <p>Admin dashboard</p>
      {/* type="password": the key is hidden on screen. */}
      <input
        type="password"
        placeholder="Admin API key"
        value={key}
        onChange={(e) => setKey(e.target.value)}
        autoFocus
      />
      <button type="submit" disabled={checking || key === ''}>
        {checking ? 'Checking...' : 'Log in'}
      </button>
      {error && <p className="error">{error}</p>}
      <p className="hint">The key is kept in memory only: refreshing the page logs you out.</p>
    </form>
  )
}
