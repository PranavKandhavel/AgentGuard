import { describe, expect, it } from 'vitest'
import type { AuditEntry } from './api'
import { bucketize, chartScale, countKinds, perAgent, toEvent, topReasons, type FeedEvent } from './feed'

const NOW = new Date('2026-12-13T10:00:00Z').getTime()

function entry(action: string, outcome: string, details: Record<string, unknown> = {}, actor = 'agent:bot_1'): AuditEntry {
  return { id: 1, created_at: '2026-12-13T09:59:00Z', actor, action, target: 'lookup_order', outcome, details }
}

function event(kind: FeedEvent['kind'], secondsAgo: number, agent = 'bot_1', detail = ''): FeedEvent {
  return { id: secondsAgo, at: NOW - secondsAgo * 1000, kind, agent, tool: 't', detail, masked: false }
}

describe('toEvent', () => {
  it('turns a successful call into "allowed" and notes masking', () => {
    const e = toEvent(entry('tool_call.completed', 'ok', { masked: { EMAIL: 1, CARD: 1 } }))
    expect(e).toMatchObject({ kind: 'allowed', agent: 'bot_1', masked: true, detail: 'masked EMAIL, CARD' })
  })
  it('shows a withheld reply (prompt injection) as "withheld"', () => {
    expect(toEvent(entry('tool_call.completed', 'blocked', { reason: 'possible prompt injection' }))?.kind).toBe('withheld')
  })
  it('keeps the reason of a denied call', () => {
    const e = toEvent(entry('tool_call.denied', 'denied', { reason: "argument 'q' looks like sql injection" }))
    expect(e).toMatchObject({ kind: 'blocked', detail: "argument 'q' looks like sql injection" })
  })
  it('marks parked calls as held and failed logins as auth', () => {
    expect(toEvent(entry('tool_call.parked', 'pending', { approval_id: 7 }))?.detail).toContain('#7')
    expect(toEvent(entry('auth.failed', 'failed', { reason: 'bad key', locked_out: true }, 'unknown'))?.detail)
      .toBe('bad key (IP locked out)')
  })
  it('skips entries the feed does not show (admin setup, intents)', () => {
    expect(toEvent(entry('policy.create', 'succeeded', {}, 'admin'))).toBeNull()
    expect(toEvent(entry('tool_call.forwarding', 'intent'))).toBeNull()
  })
})

describe('bucketize', () => {
  it('puts events into time slices, oldest slice first', () => {
    const buckets = bucketize([event('allowed', 5), event('blocked', 5), event('allowed', 295)], NOW, 300_000, 30)
    expect(buckets).toHaveLength(30)
    expect(buckets[29]).toMatchObject({ allowed: 1, blocked: 1 })
    expect(buckets[0].allowed).toBe(1)
  })
  it('groups auth failures and withheld replies with blocked, ignores old events', () => {
    const buckets = bucketize([event('auth', 1), event('withheld', 1), event('allowed', 999)], NOW)
    expect(buckets.at(-1)?.blocked).toBe(2)
    expect(buckets.reduce((sum, b) => sum + b.allowed, 0)).toBe(0)
  })
})

describe('tables', () => {
  const events = [
    event('allowed', 10, 'good_bot'), event('allowed', 10, 'good_bot'),
    event('blocked', 10, 'bad_bot', "argument 'x' looks like sql injection"),
    event('blocked', 10, 'bad_bot', "argument 'y' looks like sql injection"),
    event('auth', 10, 'unknown', 'missing or invalid credentials'),
  ]
  it('counts kinds since a time', () => {
    expect(countKinds(events, NOW - 60_000)).toMatchObject({ allowed: 2, blocked: 2, auth: 1 })
    expect(countKinds(events, NOW).allowed).toBe(0)
  })
  it('lists the most-stopped agents first, without "unknown"', () => {
    expect(perAgent(events, 0).map((r) => r.agent)).toEqual(['bad_bot', 'good_bot'])
  })
  it('merges reasons that differ only by argument name', () => {
    expect(topReasons(events, 0)[0]).toEqual(['looks like sql injection', 2])
  })
})

describe('chartScale', () => {
  it('ignores one or two flood spikes', () => {
    expect(chartScale([70, 4, 6, 5, 3])).toBe(8) // third biggest is 5 -> 5 * 1.5 = 7.5 -> 8
  })
  it('uses the tallest bar when there are no spikes', () => {
    expect(chartScale([6, 7, 8, 7])).toBe(8)
  })
  it('never goes below 5, so a quiet chart does not look busy', () => {
    expect(chartScale([1, 0, 0])).toBe(5)
    expect(chartScale([])).toBe(5)
  })
})
