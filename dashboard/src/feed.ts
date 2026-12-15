// The Live tab's logic, kept PURE (no React, no network) so it is easy to test.
// Audit entries come in; feed events, counts, chart buckets and tables come out.
import type { AuditEntry } from './api'

export type Kind = 'allowed' | 'blocked' | 'held' | 'throttled' | 'withheld' | 'auth' | 'decision' | 'error'

export type FeedEvent = {
  id: number
  at: number        // milliseconds since 1970 (Date.getTime())
  kind: Kind
  agent: string
  tool: string
  detail: string
  masked: boolean   // personal data was hidden from the agent's reply
}

/** "agent:support_bot_ab12" -> "support_bot_ab12"; "admin" stays "admin". */
export function agentName(actor: string): string {
  return actor.startsWith('agent:') ? actor.slice('agent:'.length) : actor
}

const text = (value: unknown): string => (value === undefined || value === null ? '' : String(value))

/** One audit entry -> one feed event, or null for entries the feed does not show. */
export function toEvent(entry: AuditEntry): FeedEvent | null {
  const base = {
    id: entry.id,
    at: new Date(entry.created_at).getTime(),
    agent: agentName(entry.actor),
    tool: entry.target,
    detail: '',
    masked: false,
  }
  const d = entry.details
  switch (entry.action) {
    case 'tool_call.completed': {
      if (entry.outcome === 'blocked') return { ...base, kind: 'withheld', detail: text(d.reason) }
      if (entry.outcome !== 'ok') return { ...base, kind: 'error', detail: `tool failed (${text(d.status_code)})` }
      const masked = typeof d.masked === 'object' && d.masked !== null ? Object.keys(d.masked) : []
      return { ...base, kind: 'allowed', masked: masked.length > 0,
               detail: masked.length ? `masked ${masked.join(', ')}` : '' }
    }
    case 'tool_call.denied':
      return { ...base, kind: 'blocked', detail: text(d.reason) }
    case 'tool_call.parked':
      return { ...base, kind: 'held', detail: `waiting for a human (#${text(d.approval_id)})` }
    case 'tool_call.throttled':
      return { ...base, kind: 'throttled', detail: text(d.reason) }
    case 'auth.failed':
      return { ...base, kind: 'auth', tool: '', detail: text(d.reason) + (d.locked_out ? ' (IP locked out)' : '') }
    case 'approval.approve':
    case 'approval.reject':
    case 'approval.expired':
      return { ...base, kind: 'decision', tool: '', detail: `${entry.action.split('.')[1]} #${entry.target}` }
    default:
      return null // admin setup, tokens, "forwarding" intents: not interesting to watch
  }
}

/** The chart groups kinds into four series. */
export type Series = 'allowed' | 'held' | 'throttled' | 'blocked'

export function seriesOf(kind: Kind): Series | null {
  if (kind === 'allowed' || kind === 'error') return 'allowed' // the guard let it through
  if (kind === 'blocked' || kind === 'auth' || kind === 'withheld') return 'blocked'
  if (kind === 'held' || kind === 'throttled') return kind
  return null // decisions are made by humans, not traffic
}

export type Bucket = Record<Series, number>
const emptyBucket = (): Bucket => ({ allowed: 0, held: 0, throttled: 0, blocked: 0 })

/**
 * Split the last `windowMs` into `count` equal time slices and count events per series.
 * Bucket 0 is the oldest. Events outside the window are ignored.
 */
export function bucketize(events: FeedEvent[], now: number, windowMs = 5 * 60_000, count = 30): Bucket[] {
  const buckets = Array.from({ length: count }, emptyBucket)
  const start = now - windowMs
  const width = windowMs / count
  for (const event of events) {
    const series = seriesOf(event.kind)
    if (series === null || event.at < start || event.at > now) continue
    const index = Math.min(count - 1, Math.floor((event.at - start) / width))
    buckets[index][series] += 1
  }
  return buckets
}

/** How many events of each kind happened since `since`. */
export function countKinds(events: FeedEvent[], since: number): Record<Kind, number> {
  const counts: Record<Kind, number> = { allowed: 0, blocked: 0, held: 0, throttled: 0, withheld: 0, auth: 0, decision: 0, error: 0 }
  for (const event of events) if (event.at >= since) counts[event.kind] += 1
  return counts
}

export type AgentRow = { agent: string; allowed: number; stopped: number; total: number }

/** Per agent: how much got through vs how much the guard stopped. Most-stopped first. */
export function perAgent(events: FeedEvent[], since: number): AgentRow[] {
  const rows = new Map<string, AgentRow>()
  for (const event of events) {
    const series = seriesOf(event.kind)
    if (event.at < since || series === null || event.agent === 'unknown') continue
    const row = rows.get(event.agent) ?? { agent: event.agent, allowed: 0, stopped: 0, total: 0 }
    if (series === 'allowed') row.allowed += 1
    else if (series === 'blocked' || series === 'throttled') row.stopped += 1
    row.total += 1
    rows.set(event.agent, row)
  }
  return [...rows.values()].sort((a, b) => b.stopped / b.total - a.stopped / a.total || b.total - a.total)
}

/** The most common reasons for stopping a call, e.g. "looks like sql injection". */
export function topReasons(events: FeedEvent[], since: number, limit = 5): [string, number][] {
  const counts = new Map<string, number>()
  for (const event of events) {
    if (event.at < since || seriesOf(event.kind) !== 'blocked' || !event.detail) continue
    // "argument 'order_id' looks like sql injection" -> "looks like sql injection"
    const reason = event.detail.replace(/^argument '[^']*' /, '')
    counts.set(reason, (counts.get(reason) ?? 0) + 1)
  }
  return [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, limit)
}

/**
 * The chart's top value. A flood burst (one bar of 70) would squash every
 * normal bar flat, so we ignore the two biggest bars, scale to 1.5x the next
 * one, and let the chart CLIP taller bars (it labels them with their real count).
 */
export function chartScale(totals: number[]): number {
  const sorted = [...totals].sort((a, b) => b - a)
  const top = sorted[0] ?? 0
  const third = sorted[2] ?? 0
  return Math.max(5, Math.min(top, Math.ceil(third * 1.5)))
}
