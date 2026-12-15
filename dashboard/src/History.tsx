import { useEffect, useState } from 'react'
import { ApiError, listApprovals, type Approval } from './api'
import { asText, formatTime } from './time'

type Props = {
  adminKey: string
  onUnauthorized: () => void
}

// Every approval that is no longer pending, newest first. Loaded once when
// the tab opens (switch tabs to reload): history does not change by itself.
export function History({ adminKey, onUnauthorized }: Props) {
  const [approvals, setApprovals] = useState<Approval[]>([])
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    listApprovals(adminKey)
      .then((all) => setApprovals(all.filter((a) => a.status !== 'pending').reverse()))
      .catch((e) => {
        if (e instanceof ApiError && e.status === 401) onUnauthorized()
        else setError(e instanceof Error ? e.message : String(e))
      })
  }, [adminKey, onUnauthorized])

  return (
    <section>
      <h2>History ({approvals.length})</h2>
      {error && <p className="error">{error}</p>}
      <table>
        <thead>
          <tr><th>#</th><th>Agent</th><th>Tool</th><th>Arguments</th><th>Status</th><th>Decided</th><th>Result / error</th></tr>
        </thead>
        <tbody>
          {approvals.map((a) => (
            <tr key={a.id}>
              <td>{a.id}</td>
              <td>{a.agent_name}</td>
              <td><code>{a.tool_name}</code></td>
              <td><pre>{asText(a.arguments)}</pre></td>
              <td><span className={`status ${a.status}`}>{a.status}</span></td>
              <td>{formatTime(a.decided_at)}</td>
              {/* The result was already masked by AgentGuard (Phase 9). */}
              <td><pre>{a.error ?? asText(a.result)}</pre></td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}
