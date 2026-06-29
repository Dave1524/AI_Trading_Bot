import { describe, expect, it } from 'vitest'

import { formatDisplayTimeFromMs, formatDisplayTimeFromSec, formatDisplayTimeWithLabel } from './displayTimezone'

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

describe('formatDisplayTimeWithLabel', () => {
  it('returns em-dash for nullish or NaN input', () => {
    expect(formatDisplayTimeWithLabel(null)).toBe('—')
    expect(formatDisplayTimeWithLabel(undefined)).toBe('—')
    expect(formatDisplayTimeWithLabel(Number.NaN)).toBe('—')
  })

  it('appends CET zone abbreviation for a winter timestamp', () => {
    // 2024-01-15T12:34:56Z → 13:34:56 in Europe/Amsterdam (CET, UTC+1)
    const ms = Date.UTC(2024, 0, 15, 12, 34, 56)
    // Result should be the time string followed by a space and the zone abbrev.
    const result = formatDisplayTimeWithLabel(ms)
    expect(result).toBe('13:34:56 CET')
  })

  it('appends CEST zone abbreviation for a summer timestamp', () => {
    // 2024-07-15T12:34:56Z → 14:34:56 in Europe/Amsterdam (CEST, UTC+2)
    const ms = Date.UTC(2024, 6, 15, 12, 34, 56)
    const result = formatDisplayTimeWithLabel(ms)
    expect(result).toBe('14:34:56 CEST')
  })

  it('matches formatDisplayTimeFromMs for the time portion', () => {
    const ms = Date.UTC(2024, 2, 1, 12, 34, 56)
    const plain = formatDisplayTimeFromMs(ms)
    const labeled = formatDisplayTimeWithLabel(ms)
    // The labeled version starts with the same time string.
    expect(labeled.startsWith(plain)).toBe(true)
    // And has a space + zone suffix.
    expect(labeled).toMatch(/^\d{2}:\d{2}:\d{2} \w+$/)
  })
})
