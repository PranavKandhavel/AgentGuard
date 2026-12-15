import { useState, type FormEvent } from 'react'
import { ApiError, listApprovals } from './api'
import { Shield } from './Shield'

type Props = {
  onLogin: (adminKey: string) => void
}

// The animated "agent -> guard -> tool" picture. Pure CSS animation (see
// .pipeline in index.css): green packets pass the guard, red ones stop at it.
function Pipeline() {
  return (
    <div className="pipeline" aria-hidden="true">
      <div className="node">AGENT</div>
      <div className="wire">
        <span className="packet ok p1" />
        <span className="packet bad p2" />
        <span className="packet ok p3" />
      </div>
      <div className="node guard"><Shield size={30} /></div>
      <div className="wire">
        <span className="packet ok p1 late" />
        <span className="packet ok p3 late" />
      </div>
      <div className="node">TOOL</div>
    </div>
  )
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
      if (e instanceof ApiError && e.status === 401) setError('Access denied: wrong admin key.')
      // Phase 8: 10 bad keys a minute from one IP locks that IP out.
      else if (e instanceof ApiError && e.status === 429) setError('Locked out: too many failed tries. Wait a minute.')
      else setError(e instanceof Error ? e.message : 'Login failed.')
    } finally {
      setChecking(false)
    }
  }

  return (
    <div className="login-screen">
      <form className="login glow-card" onSubmit={handleSubmit}>
        <div className="brand">
          <Shield size={34} />
          <div>
            <h1>AgentGuard</h1>
            <p className="tagline">Policy gateway for AI agents</p>
          </div>
        </div>

        <Pipeline />

        <label className="field">
          <span>Admin key</span>
          {/* type="password": the key is hidden on screen. */}
          <input
            type="password"
            placeholder="••••••••••••••••"
            value={key}
            onChange={(e) => setKey(e.target.value)}
            autoFocus
            autoComplete="off"
          />
        </label>
        <button type="submit" className="primary magnetic" disabled={checking || key === ''}>
          {checking ? 'Verifying…' : 'Unlock console'}
        </button>
        {error && <p className="error" role="alert">{error}</p>}
        <p className="hint">The key lives in memory only. Refreshing the page locks the console again.</p>
      </form>
    </div>
  )
}
