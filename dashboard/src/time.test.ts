// Tests for time.ts. Run: npm test   (Vitest: like pytest, for JavaScript)
import { describe, expect, it } from 'vitest'
import { asText, fractionLeft, timeLeft } from './time'

// A fixed "now", so the tests give the same answer every time they run.
const NOW = new Date('2026-12-13T10:00:00Z')

describe('timeLeft (your function)', () => {
  it('shows minutes and seconds', () => {
    expect(timeLeft('2026-12-13T10:04:10Z', NOW)).toBe('4m 10s')
  })
  it('shows only seconds under a minute', () => {
    expect(timeLeft('2026-12-13T10:00:45Z', NOW)).toBe('45s')
  })
  it('shows exactly one minute as 1m 0s', () => {
    expect(timeLeft('2026-12-13T10:01:00Z', NOW)).toBe('1m 0s')
  })
  it('rounds down to whole seconds', () => {
    expect(timeLeft('2026-12-13T10:00:59.900Z', NOW)).toBe('59s')
  })
  it('says expired at exactly the expiry time', () => {
    expect(timeLeft('2026-12-13T10:00:00Z', NOW)).toBe('expired')
  })
  it('says expired after the expiry time', () => {
    expect(timeLeft('2026-12-13T09:00:00Z', NOW)).toBe('expired')
  })
  it('says expired with under one second left', () => {
    // 0.5 s left rounds down to 0 s: nothing a human could still do in time.
    expect(timeLeft('2026-12-13T10:00:00.500Z', NOW)).toBe('expired')
  })
  it('handles more than an hour as minutes', () => {
    expect(timeLeft('2026-12-13T11:30:05Z', NOW)).toBe('90m 5s')
  })
  it('says unknown for garbage', () => {
    expect(timeLeft('not a time', NOW)).toBe('unknown')
  })
})

describe('fractionLeft (countdown bar)', () => {
  const CREATED = '2026-12-13T09:55:00Z' // 5 minutes before NOW
  it('is 0.5 halfway through the window', () => {
    expect(fractionLeft(CREATED, '2026-12-13T10:05:00Z', NOW)).toBe(0.5)
  })
  it('is 0 once expired, never negative', () => {
    expect(fractionLeft(CREATED, '2026-12-13T09:59:00Z', NOW)).toBe(0)
  })
  it('is at most 1, even if the clocks disagree', () => {
    expect(fractionLeft('2026-12-13T10:01:00Z', '2026-12-13T10:06:00Z', NOW)).toBe(1)
  })
  it('is 0 for garbage or an empty window', () => {
    expect(fractionLeft('nonsense', '2026-12-13T10:05:00Z', NOW)).toBe(0)
    expect(fractionLeft(CREATED, CREATED, NOW)).toBe(0)
  })
})

describe('asText', () => {
  it('turns objects into JSON text', () => {
    expect(asText({ a: 1 })).toBe('{\n "a": 1\n}')
  })
  it('keeps HTML as plain characters (React shows them, never runs them)', () => {
    expect(asText({ x: '<script>' })).toContain('<script>')
  })
  it('has a fallback for undefined', () => {
    expect(asText(undefined)).toBe('-')
  })
})
