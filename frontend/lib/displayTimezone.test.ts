import { describe, expect, it } from 'vitest'

import { formatDisplayTimeFromMs, formatDisplayTimeFromSec } from './displayTimezone'

describe('formatDisplayTimeFromMs', () => {
  it('returns em-dash for nullish or NaN input', () => {
    expect(formatDisplayTimeFromMs(null)).toBe('—')
    expect(formatDisplayTimeFromMs(undefined)).toBe('—')
    expect(formatDisplayTimeFromMs(Number.NaN)).toBe('—')
  })

  it('formats a millisecond timestamp as HH:MM:SS in Europe/Amsterdam', () => {
    // 2024-03-01T12:34:56Z → 13:34:56 in Europe/Amsterdam (CET, UTC+1)
    const ms = Date.UTC(2024, 2, 1, 12, 34, 56)
    expect(formatDisplayTimeFromMs(ms)).toBe('13:34:56')
  })
})

describe('formatDisplayTimeFromSec', () => {
  it('returns em-dash for nullish or NaN input', () => {
    expect(formatDisplayTimeFromSec(null)).toBe('—')
    expect(formatDisplayTimeFromSec(undefined)).toBe('—')
    expect(formatDisplayTimeFromSec(Number.NaN)).toBe('—')
  })

  it('formats a second-precision timestamp identically to its ms counterpart', () => {
    const sec = Date.UTC(2024, 2, 1, 12, 34, 56) / 1000
    expect(formatDisplayTimeFromSec(sec)).toBe(formatDisplayTimeFromMs(sec * 1000))
  })

  it('handles epoch 0', () => {
    expect(formatDisplayTimeFromSec(0)).toBe(formatDisplayTimeFromMs(0))
  })
})
