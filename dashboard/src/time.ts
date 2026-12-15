// Small pure helpers for showing times. Pure = no React, no network,
// so they are easy to test (see time.test.ts).

/**
 * How long until expiresAt, as short text.   (YOUR FUNCTION)
 *
 * expiresAt: an ISO time string from the API, e.g. "2026-12-13T10:05:00Z"
 * now:       the current time as a Date (passed in, so tests can fix it)
 *
 * Rules:
 *   - 0 seconds or less left        -> "expired"
 *   - under 1 minute                -> "45s"
 *   - 1 minute or more              -> "4m 10s"   (minutes, then seconds)
 *   - round DOWN to whole seconds   (59.9 s left -> "59s")
 *   - an expiresAt that is not a valid time -> "unknown"
 *
 * Hints: new Date(text).getTime() gives milliseconds (NaN if invalid);
 *        Number.isNaN(x); Math.floor(x); 1 second = 1000 ms.
 */
export function timeLeft(expiresAt: string, now: Date): string {
  const expiryMs = new Date(expiresAt).getTime()
  if (Number.isNaN(expiryMs)) return 'unknown'

  const secondsLeft = Math.floor((expiryMs - now.getTime()) / 1000)
  if (secondsLeft <= 0) return 'expired'
  if (secondsLeft < 60) return `${secondsLeft}s`

  const minutes = Math.floor(secondsLeft / 60)
  const seconds = secondsLeft % 60
  return `${minutes}m ${seconds}s`
}

/**
 * How much of an approval's time window is left, from 1 (just created) to 0 (expired).
 * Drives the draining countdown bar. Bad or odd input -> 0 (show it as used up).
 */
export function fractionLeft(createdAt: string, expiresAt: string, now: Date): number {
  const start = new Date(createdAt).getTime()
  const end = new Date(expiresAt).getTime()
  if (Number.isNaN(start) || Number.isNaN(end) || end <= start) return 0
  const left = (end - now.getTime()) / (end - start)
  return Math.min(1, Math.max(0, left)) // clamp into 0..1
}

/** "2026-12-13T06:50:44Z" -> the local date and time, e.g. "13/12/2026, 12:20:44". */
export function formatTime(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString() : '-'
}

/** Any value as readable text. JSON.stringify(undefined) is undefined, hence the fallback. */
export function asText(value: unknown): string {
  return JSON.stringify(value, null, 1) ?? '-'
}
