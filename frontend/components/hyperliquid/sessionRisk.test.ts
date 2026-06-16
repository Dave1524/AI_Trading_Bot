import { describe, expect, it } from 'vitest'

import type { HLSystemStatus } from '../../schemas/hyperliquid'
import {
  MODERATE_THRESHOLD,
  SAFE_THRESHOLD,
  bandTone,
  computeSessionRiskScore,
  deriveSessionHealth,
  formatPnl,
  pnlTone,
  riskBand,
} from './sessionRisk'

// ---------------------------------------------------------------------------
// Fixtures
// ---------------------------------------------------------------------------

const _cleanInputs = {
  halted: false,
  paused: false,
  consecutiveRejects: 0,
  signalAgeSec: 30,
  netPnlUsd: 10,
}

function _statusWith(overrides: Partial<HLSystemStatus>): HLSystemStatus {
  return {
    automationStatus: 'active',
    paperMode: true,
    liveModeEnabled: false,
    stale: false,
    hlFeedStale: false,
    polyDataStale: false,
    halted: false,
    paused: false,
    warning: null,
    killSwitchActive: false,
    circuitBreaker: { active: false, reason: null, consecutiveRejects: 0 },
    metrics: { signalsTotal: 12, fillsTotal: 4, rejectsTotal: 1, feedLatencyMs: 45 },
    ...overrides,
  }
}

// ---------------------------------------------------------------------------
// riskBand — band thresholds
// ---------------------------------------------------------------------------

describe('riskBand', () => {
  it.each([
    [SAFE_THRESHOLD, 'safe'],
    [85, 'safe'],
    [100, 'safe'],
    [MODERATE_THRESHOLD, 'moderate'],
    [55, 'moderate'],
    [69, 'moderate'],
    [39, 'elevated'],
    [20, 'elevated'],
    [0, 'elevated'],
  ] as const)('classifies score %i as %s', (score, band) => {
    expect(riskBand(score)).toBe(band)
  })
})

// ---------------------------------------------------------------------------
// computeSessionRiskScore
// ---------------------------------------------------------------------------

describe('computeSessionRiskScore', () => {
  it('returns the 80 base (safe) for a clean session', () => {
    const score = computeSessionRiskScore(_cleanInputs)
    expect(score).toBe(80)
    expect(riskBand(score)).toBe('safe')
  })

  it.each([
    ['halted', { ..._cleanInputs, halted: true }],
    ['paused', { ..._cleanInputs, paused: true }],
  ] as const)('drops to an elevated band when %s', (_name, inputs) => {
    expect(riskBand(computeSessionRiskScore(inputs))).toBe('elevated')
  })

  it.each([
    ['1 reject', 1, 75],
    ['3 rejects', 3, 65],
    ['5 rejects', 5, 55],
    ['penalty caps at 5 rejects (10 == 5)', 10, 55],
  ] as const)('penalises consecutive rejects — %s', (_name, rejects, expected) => {
    expect(computeSessionRiskScore({ ..._cleanInputs, consecutiveRejects: rejects })).toBe(expected)
  })

  it.each([
    ['fresh at the 120s boundary — no penalty', 120, 80],
    ['stale just past 120s — -10', 121, 70],
    ['very stale — -10', 600, 70],
  ] as const)('applies the stale-signal penalty — %s', (_name, ageSec, expected) => {
    expect(computeSessionRiskScore({ ..._cleanInputs, signalAgeSec: ageSec })).toBe(expected)
  })

  it('penalises negative day P&L by 5', () => {
    expect(computeSessionRiskScore({ ..._cleanInputs, netPnlUsd: -1 })).toBe(75)
  })

  it.each([
    ['best case stays within ceiling', _cleanInputs, 80],
    [
      'worst case clamps to the 0 floor',
      { halted: true, paused: true, consecutiveRejects: 20, signalAgeSec: 9999, netPnlUsd: -9999 },
      0,
    ],
  ] as const)('clamps to [0, 100] — %s', (_name, inputs, expected) => {
    const score = computeSessionRiskScore(inputs)
    expect(score).toBe(expected)
    expect(score).toBeGreaterThanOrEqual(0)
    expect(score).toBeLessThanOrEqual(100)
  })
})

// ---------------------------------------------------------------------------
// deriveSessionHealth — system-status → {score, band}
// ---------------------------------------------------------------------------

describe('deriveSessionHealth', () => {
  it('derives score + band from a nominal status', () => {
    expect(deriveSessionHealth(_statusWith({}), 50)).toEqual({ score: 80, band: 'safe' })
  })

  it('defaults to a clean score when status is null', () => {
    expect(deriveSessionHealth(null, 50)).toEqual({ score: 80, band: 'safe' })
  })

  it('reflects a halted status as an elevated band', () => {
    const status = _statusWith({
      halted: true,
      circuitBreaker: { active: true, reason: 'consecutive_rejects', consecutiveRejects: 5 },
    })
    expect(deriveSessionHealth(status, -20).band).toBe('elevated')
  })

  it('applies the negative-P&L penalty via netPnlUsd', () => {
    expect(deriveSessionHealth(_statusWith({}), -1).score).toBe(75)
  })
})

// ---------------------------------------------------------------------------
// Display helpers
// ---------------------------------------------------------------------------

describe('bandTone', () => {
  it.each([
    ['safe', 'success'],
    ['moderate', 'neutral'],
    ['elevated', 'danger'],
  ] as const)('maps the %s band to the %s tone', (band, tone) => {
    expect(bandTone(band)).toBe(tone)
  })
})

describe('pnlTone', () => {
  it.each([
    [null, 'neutral'],
    [0, 'neutral'],
    [10, 'success'],
    [-10, 'danger'],
  ] as const)('maps P&L %s to the %s tone', (pnl, tone) => {
    expect(pnlTone(pnl)).toBe(tone)
  })
})

describe('formatPnl', () => {
  it.each([
    [null, '—'],
    [0, '+$0.00'],
    [42.75, '+$42.75'],
    [-10, '$-10.00'],
  ] as const)('formats %s as "%s"', (pnl, out) => {
    expect(formatPnl(pnl)).toBe(out)
  })
})
