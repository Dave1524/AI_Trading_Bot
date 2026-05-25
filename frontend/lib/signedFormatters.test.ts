import { describe, expect, it } from 'vitest'

import { formatSignedPct, formatSignedUsd } from './signedFormatters'

describe('formatSignedUsd', () => {
  it.each([
    [108.025, '+$108.03'],
    [0, '+$0.00'],
    [-12, '-$12.00'],
    [-0.5, '-$0.50'],
    [1_234.5, '+$1,234.50'],
  ] as const)('formats %s as %s', (input, expected) => {
    expect(formatSignedUsd(input)).toBe(expected)
  })
})

describe('formatSignedPct', () => {
  it.each([
    [0.38, '+0.38%'],
    [-1.2, '-1.20%'],
    [0, '+0.00%'],
    [10, '+10.00%'],
  ] as const)('formats %s as %s with default precision', (input, expected) => {
    expect(formatSignedPct(input)).toBe(expected)
  })

  it('honours a custom digits argument', () => {
    expect(formatSignedPct(0.3812, 4)).toBe('+0.3812%')
    expect(formatSignedPct(2, 0)).toBe('+2%')
  })
})
