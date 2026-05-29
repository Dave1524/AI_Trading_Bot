import { describe, expect, it } from 'vitest'

import { humanizeEnum } from './humanizeEnum'

describe('humanizeEnum', () => {
  it.each([
    ['snake_case', 'hl_mean_reversion', 'Hl mean reversion'],
    ['snake_case multi-word', 'circuit_breaker_tripped', 'Circuit breaker tripped'],
    ['SCREAMING_SNAKE', 'CIRCUIT_BREAKER_TRIPPED', 'Circuit breaker tripped'],
    ['single word lower', 'halted', 'Halted'],
    ['single word upper', 'HALTED', 'Halted'],
    ['mixed case', 'Hl_Mean_Reversion', 'Hl mean reversion'],
    ['already humanised passes through', 'Mean reversion', 'Mean reversion'],
    ['empty string', '', ''],
    ['only underscores collapse', '___', ''],
    ['leading/trailing underscores trimmed', '_consecutive_rejects_', 'Consecutive rejects'],
    ['number-bearing tokens kept', 'level_2_warning', 'Level 2 warning'],
  ])('converts %s', (_label, input, expected) => {
    expect(humanizeEnum(input)).toBe(expected)
  })
})
