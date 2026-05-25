import { describe, expect, it } from 'vitest'

import { pnlTone } from './pnlTone'

describe('pnlTone', () => {
  it.each([
    [1.5, 'success'],
    [0.0001, 'success'],
    [0, 'success'],
    [-0.0001, 'danger'],
    [-0.2, 'danger'],
    [null, 'neutral'],
    [undefined, 'neutral'],
    [Number.NaN, 'neutral'],
  ] as const)('maps %s → %s', (input, expected) => {
    expect(pnlTone(input)).toBe(expected)
  })
})
