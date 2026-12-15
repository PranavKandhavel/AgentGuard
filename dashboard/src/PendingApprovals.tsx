import { useCallback, useEffect, useState } from 'react'
import { ApiError, approve, listApprovals, reject, type Approval } from './api'
import { asText, fractionLeft, timeLeft } from './time'

type Props = {
  adminKey: string
  onUnauthorized: () => void
}

type Notice = { kind: 'ok' | 'warn' | 'bad'; text: string }

const REFRESH_MS = 5000 // reload the list every 5 s, so new requests show up by themselves

// The heart of Phase 11: calls waiting for a human, with Approve / Reject.
export function PendingApprovals({ adminKey, onUnauthorized }: Props) {
  const [approvals, setApprovals] = useState<Approval[]>([])
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<Notice | null>(null)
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
    setNotice(null)
    try {
      if (choice === 'approve') {
        // Waits while AgentGuard RUNS the tool (up to its 5 s timeout).
        const done = await approve(adminKey, approval.id)
        setNotice(done.error
          ? { kind: 'bad', text: `#${done.id} ${done.status}: ${done.error}` }
          : { kind: 'ok', text: `#${done.id} executed. Result: ${asText(done.result)}` })
      } else {
        const done = await reject(adminKey, approval.id)
        setNotice({ kind: 'warn', text: `#${done.id} rejected. The call never ran.` })
      }
    } catch (e) {
      // 409: someone else decided first, or it expired. The backend already
      // made sure the tool did not run twice; we only explain what happened.
      if (e instanceof ApiError && e.status === 409) setNotice({ kind: 'warn', text: `#${approval.id}: ${e.message}` })
      else showError(e)
    } finally {
      setBusyId(null)
      await load()
    }
  }

  const agents = new Set(approvals.map((a) => a.agent_name)).size
  const soonest = approvals.length
    ? timeLeft(approvals.reduce((a, b) => (a.expires_at < b.expires_at ? a : b)).expires_at, now)
    : '-'

  return (
    <section>
      <div className="stats">
        <div className="stat glow-card"><span>Awaiting decision</span><b className="amber">{approvals.length}</b></div>
        <div className="stat glow-card"><span>Agents waiting</span><b>{agents}</b></div>
        <div className="stat glow-card"><span>Next expiry</span><b className="mono">{soonest}</b></div>
        <div className="stat glow-card"><span>Auto refresh</span><b className="mono"><i className="spinner" />5s</b></div>
      </div>

      {error && <p className="error" role="alert">{error}</p>}
      {/* Messages are plain text in {...}: React escapes them like everything else. */}
      {notice && <p className={`notice ${notice.kind}`} role="status">{notice.text}</p>}

      {approvals.length === 0 ? (
        <div className="empty glow-card">
          <div className="radar" aria-hidden="true" />
          <p>All clear. No tool calls are waiting for a human.</p>
        </div>
      ) : (
        <div className="cards">
          {approvals.map((a) => {
            const left = fractionLeft(a.created_at, a.expires_at, now)
            return (
              // key= tells React which card is which, so it updates the right one.
              <article key={a.id} className={`card glow-card ${busyId === a.id ? 'busy' : ''}`}>
                <div className="card-head">
                  <span className="id">#{a.id}</span>
                  <span className="route">
                    <span className="agent">{a.agent_name}</span>
                    <span className="arrow">→</span>
                    <code className="tool">{a.tool_name}</code>
                  </span>
                  <span className={`countdown ${left < 0.2 ? 'urgent' : ''}`}>{timeLeft(a.expires_at, now)}</span>
                </div>
                <div className="timer"><div className="timer-fill" style={{ width: `${left * 100}%` }} /></div>
                {/* Agent-chosen text, shown with {...}: React ESCAPES it, so
                    "<script>" appears as characters and never runs (no XSS).
                    Never use dangerouslySetInnerHTML here. */}
                <pre className="args">{asText(a.arguments)}</pre>
                <div className="actions">
                  <button className="approve magnetic" data-cursor="approve" disabled={busyId !== null}
                    onClick={() => decide(a, 'approve')}>
                    {busyId === a.id ? 'Running…' : 'Approve'}
                  </button>
                  <button className="reject magnetic" data-cursor="reject" disabled={busyId !== null}
                    onClick={() => decide(a, 'reject')}>
                    Reject
                  </button>
                </div>
              </article>
            )
          })}
        </div>
      )}
    </section>
  )
}
