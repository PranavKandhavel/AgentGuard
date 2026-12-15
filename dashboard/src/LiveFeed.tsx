import { useEffect, useRef, useState } from 'react'
import { ApiError, listAudit } from './api'
import { bucketize, chartScale, countKinds, perAgent, toEvent, topReasons, type Bucket, type FeedEvent, type Kind } from './feed'

type Props = {
  adminKey: string
  onUnauthorized: () => void
}

const POLL_MS = 2000
const WINDOW_MS = 5 * 60_000   // stats, chart and tables cover the last 5 minutes
const KEEP = 3000              // events kept in memory (older ones are dropped)
const SHOWN = 60               // rows in the feed

const LABEL: Record<Kind, string> = {
  allowed: 'ALLOWED', blocked: 'BLOCKED', held: 'HELD', throttled: 'THROTTLED',
  withheld: 'WITHHELD', auth: 'AUTH FAIL', decision: 'HUMAN', error: 'TOOL ERR',
}

// The Live tab: every decision AgentGuard makes, as it happens.
// It polls GET /audit?after_id=<last id seen>, so each poll carries only new entries.
export function LiveFeed({ adminKey, onUnauthorized }: Props) {
  const [events, setEvents] = useState<FeedEvent[]>([])
  const [error, setError] = useState<string | null>(null)
  const [paused, setPaused] = useState(false)
  const [now, setNow] = useState(() => Date.now())
  // A ref, not state: changing it must not redraw anything. It survives redraws.
  const lastId = useRef<number | undefined>(undefined)
  const [freshFrom, setFreshFrom] = useState(Infinity) // ids >= this flash as "new"

  useEffect(() => {
    let stopped = false
    async function poll() {
      try {
        const entries = await listAudit(adminKey, lastId.current)
        if (stopped || entries.length === 0) return
        const first = lastId.current === undefined
        lastId.current = entries[entries.length - 1].id
        const fresh = entries.map(toEvent).filter((e): e is FeedEvent => e !== null)
        setFreshFrom(first ? Infinity : entries[0].id) // the first load does not flash
        setEvents((old) => [...old, ...fresh].slice(-KEEP))
        setError(null)
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) onUnauthorized()
        else setError(e instanceof Error ? e.message : String(e))
      } finally {
        if (!stopped) setNow(Date.now())
      }
    }
    if (paused) return
    poll()
    const timer = setInterval(poll, POLL_MS)
    return () => { stopped = true; clearInterval(timer) } // cleanup: stop polling when hidden or paused
  }, [adminKey, onUnauthorized, paused])

  const since = now - WINDOW_MS
  const counts = countKinds(events, since)
  const buckets = bucketize(events, now, WINDOW_MS, 30)
  const agents = perAgent(events, since).slice(0, 6)
  const reasons = topReasons(events, since)
  const feed = events.slice(-SHOWN).reverse() // newest on top

  return (
    <section className="live-view">
      <div className="stats">
        <Stat label="Allowed" value={counts.allowed + counts.error} tone="green" />
        <Stat label="Blocked" value={counts.blocked + counts.auth + counts.withheld} tone="red" />
        {/* Only the FIRST refusal of a flood is logged per minute (Phase 8), so this counts floods, not calls. */}
        <Stat label="Floods throttled" value={counts.throttled} tone="amber" />
        <Stat label="Held for a human" value={counts.held} tone="cyan" />
      </div>

      {error && <p className="error" role="alert">{error}</p>}

      <div className="panel glow-card chart-panel">
        <div className="panel-head">
          <h3>Traffic, last 5 minutes</h3>
          <Legend />
          <button className="ghost small" onClick={() => setPaused((p) => !p)}>{paused ? 'Resume' : 'Pause'}</button>
        </div>
        <Chart buckets={buckets} />
      </div>

      <div className="live-grid">
        <div className="panel glow-card">
          <div className="panel-head">
            <h3>Decisions</h3>
            <span className={`live-dot ${paused ? 'off' : ''}`}><i />{paused ? 'paused' : 'streaming'}</span>
          </div>
          {feed.length === 0 ? (
            <p className="dim pad">Waiting for traffic. Start the demo agents: <code>python -m fake_tools.traffic</code></p>
          ) : (
            <ol className="feed">
              {feed.map((e) => (
                <li key={e.id} className={`feed-row ${e.id >= freshFrom ? 'fresh' : ''}`}>
                  <span className="feed-time mono">{new Date(e.at).toLocaleTimeString()}</span>
                  <span className={`kind ${e.kind}`}>{LABEL[e.kind]}</span>
                  {/* agent, tool and detail are plain text in {...}: React escapes them. */}
                  <span className="feed-agent">{e.agent}</span>
                  {e.tool && <code className="tool">{e.tool}</code>}
                  <span className="feed-detail">{e.masked && <span className="lock">🔒 </span>}{e.detail}</span>
                </li>
              ))}
            </ol>
          )}
        </div>

        <div className="side">
          <div className="panel glow-card">
            <div className="panel-head"><h3>Agents</h3><span className="dim small-text">share stopped</span></div>
            {agents.length === 0 ? <p className="dim pad">No agents active.</p> : (
              <ul className="agents">
                {agents.map((a) => {
                  const risk = a.total ? a.stopped / a.total : 0
                  return (
                    <li key={a.agent}>
                      <span className="feed-agent">{a.agent}</span>
                      <span className="risk"><span className={`risk-fill ${risk > 0.5 ? 'high' : risk > 0.1 ? 'mid' : ''}`}
                        style={{ width: `${Math.max(4, risk * 100)}%` }} /></span>
                      <span className="mono dim">{Math.round(risk * 100)}%</span>
                    </li>
                  )
                })}
              </ul>
            )}
          </div>
          <div className="panel glow-card">
            <div className="panel-head"><h3>Why calls were stopped</h3></div>
            {reasons.length === 0 ? <p className="dim pad">Nothing blocked yet.</p> : (
              <ul className="reasons">
                {reasons.map(([reason, n]) => (
                  <li key={reason}><span>{reason}</span><b className="mono">{n}</b></li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </div>
    </section>
  )
}

function Stat({ label, value, tone }: { label: string; value: number; tone: string }) {
  return (
    <div className="stat glow-card">
      <span>{label} · 5 min</span>
      {/* key=value: a new number remounts the element, which replays its "pop" animation */}
      <b key={value} className={`${tone} pop`}>{value}</b>
    </div>
  )
}

function Legend() {
  return (
    <span className="legend">
      <i className="sw allowed" />allowed <i className="sw held" />held <i className="sw throttled" />throttled <i className="sw blocked" />blocked
    </span>
  )
}

const ORDER: (keyof Bucket)[] = ['allowed', 'held', 'throttled', 'blocked']

// A stacked bar chart drawn as plain SVG: one bar per 10-second slice.
// Bars taller than the scale are clipped and get their real count on top.
function Chart({ buckets }: { buckets: Bucket[] }) {
  const height = 140
  const barWidth = 100 / buckets.length
  const totals = buckets.map((b) => b.allowed + b.held + b.throttled + b.blocked)
  const max = chartScale(totals)
  return (
    <div className="chart-wrap">
      <svg className="chart" viewBox={`0 0 100 ${height}`} preserveAspectRatio="none" role="img"
        aria-label="Calls per 10 seconds over the last 5 minutes">
        {[0.25, 0.5, 0.75].map((f) => (
          <line key={f} x1="0" x2="100" y1={height * f} y2={height * f} className="gridline" />
        ))}
        {buckets.map((bucket, i) => {
          const shrink = Math.min(1, max / Math.max(totals[i], 1)) // clipped bars keep their colour mix
          let y = height
          return ORDER.map((series) => {
            const h = (bucket[series] * shrink / max) * (height - 6)
            y -= h
            return h > 0 ? (
              <rect key={`${i}-${series}`} className={`bar ${series}`} x={i * barWidth + barWidth * 0.15}
                y={y} width={barWidth * 0.7} height={h} rx="0.6" />
            ) : null
          })
        })}
      </svg>
      {/* HTML labels on top of the SVG (SVG text would be stretched by preserveAspectRatio="none"). */}
      {totals.map((total, i) => total > max ? (
        <span key={i} className="clip-label mono" style={{ left: `${(i + 0.5) * barWidth}%` }}>{total}</span>
      ) : null)}
    </div>
  )
}
