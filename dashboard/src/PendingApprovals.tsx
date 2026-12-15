import { useCallback, useEffect, useState } from 'react'
import { ApiError, approve, listApprovals, reject, type Approval } from './api'
import { asText, timeLeft } from './time'

type Props = {
  adminKey: string
  onUnauthorized: () => void
}

const REFRESH_MS = 5000 // reload the list every 5 s, so new requests show up by themselves

// The heart of Phase 11: calls waiting for a human, with Approve / Reject.
export function PendingApprovals({ adminKey, onUnauthorized }: Props) {
  const [approvals, setApprovals] = useState<Approval[]>([])
  const [error, setError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  // The id whose button was just clicked. While set, ALL buttons are disabled:
  // one decision at a time, and no double clicks.
  const [busyId, setBusyId] = useState<number | null>(null)
  const [now, setNow] = useState(() => new Date())

  // One place that turns an API error into what the admin sees.
  const showError = useCallback((e: unknown) => {
    if (e instanceof ApiError && e.status === 401) onUnauthorized() // key no longer valid
    else setError(e instanceof Error ? e.message : String(e))
  }, [onUnauthorized])

  const load = useCallback(async () => {
    try {
      setApprovals(await listApprovals(adminKey, 'pending'))
      setError(null)
    } catch (e) {
      showError(e)
    }
  }, [adminKey, showError])

  // useEffect = "run this after the component appears on screen".
  // The function it returns runs when the component disappears: it stops
  // the timers, otherwise they would keep calling the API forever.
  useEffect(() => {
    load()
    const refresh = setInterval(load, REFRESH_MS)
    const clock = setInterval(() => setNow(new Date()), 1000) // makes the countdowns tick
    return () => {
      clearInterval(refresh)
      clearInterval(clock)
    }
  }, [load])

  async function decide(approval: Approval, choice: 'approve' | 'reject') {
    setBusyId(approval.id)
    setMessage(null)
    try {
      if (choice === 'approve') {
        // Waits while AgentGuard RUNS the tool (up to its 5 s timeout).
        const done = await approve(adminKey, approval.id)
        setMessage(`#${done.id} ${done.status}` + (done.error ? `: ${done.error}` : `. Result: ${asText(done.result)}`))
      } else {
        const done = await reject(adminKey, approval.id)
        setMessage(`#${done.id} rejected. The call never ran.`)
      }
    } catch (e) {
      // 409: someone else decided first, or it expired. The backend already
      // made sure the tool did not run twice; we only explain what happened.
      if (e instanceof ApiError && e.status === 409) setMessage(`#${approval.id}: ${e.message}`)
      else showError(e)
    } finally {
      setBusyId(null)
      await load()
    }
  }

  return (
    <section>
      <h2>Pending approvals ({approvals.length})</h2>
      {error && <p className="error">{error}</p>}
      {message && <p className="message">{message}</p>}
      {approvals.length === 0 ? (
        <p className="empty">Nothing is waiting for a decision.</p>
      ) : (
        <table>
          <thead>
            <tr><th>#</th><th>Agent</th><th>Tool</th><th>Arguments</th><th>Time left</th><th></th></tr>
          </thead>
          <tbody>
            {/* key= tells React which row is which, so it updates the right one. */}
            {approvals.map((a) => (
              <tr key={a.id}>
                <td>{a.id}</td>
                <td>{a.agent_name}</td>
                <td><code>{a.tool_name}</code></td>
                {/* Agent-chosen text, shown with {...}: React ESCAPES it, so
                    "<script>" appears as characters and never runs (no XSS).
                    Never use dangerouslySetInnerHTML here. */}
                <td><pre>{asText(a.arguments)}</pre></td>
                <td>{timeLeft(a.expires_at, now)}</td>
                <td className="actions">
                  <button className="approve" disabled={busyId !== null} onClick={() => decide(a, 'approve')}>
                    {busyId === a.id ? 'Working...' : 'Approve'}
                  </button>
                  <button className="reject" disabled={busyId !== null} onClick={() => decide(a, 'reject')}>
                    Reject
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}
