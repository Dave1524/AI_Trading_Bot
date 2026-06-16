import type { HLSystemStatus } from '../../schemas/hyperliquid'

// ---------------------------------------------------------------------------
// Session-health risk score (pure logic)
//
// A SESSION-HEALTH score (0=unhealthy, 100=healthy). Deliberately DISTINCT from
// the M2.1 scorecard's edge-quality `risk_score` (which uses win_rate/R:R/
// drawdown). Surfaced as "Session Risk" in the terminal header.
//
// Formula (pure, no side-effects):
//   base = 80
//   - halted  → -50 (engine hard-stopped: most severe)
//   - paused  → -45 (drawdown limit: suspended — elevated always)
//   - each consecutive reject: -5 (capped at -25 total)
//   - signal stale >120 s: -10
//   - negative day P&L: -5
//   Clamped to [0, 100].
//
// Paused is -45 so 80-45=35 < MODERATE_THRESHOLD(40) → always elevated.
//
// 3-band thresholds (config-able constants, not scattered literals):
//   >= SAFE_THRESHOLD (70)     → safe      → success tone
//   >= MODERATE_THRESHOLD (40) → moderate  → neutral tone
//   <  MODERATE_THRESHOLD      → elevated  → danger tone
// ---------------------------------------------------------------------------

export const SAFE_THRESHOLD = 70
export const MODERATE_THRESHOLD = 40

export type RiskBand = 'safe' | 'moderate' | 'elevated'
export type SessionTone = 'neutral' | 'success' | 'danger'

/**
 * Classify a 0-100 session-health score into a 3-band label.
 * Bands are defined by module-level constants SAFE_THRESHOLD / MODERATE_THRESHOLD.
 */
export function riskBand(score: number): RiskBand {
  if (score >= SAFE_THRESHOLD) return 'safe'
  if (score >= MODERATE_THRESHOLD) return 'moderate'
  return 'elevated'
}

type RiskInputs = {
  halted: boolean
  paused: boolean
  consecutiveRejects: number
  signalAgeSec: number | null
  netPnlUsd: number | null
}

/**
 * Compute the 0-100 session-health score from snapshot signals.
 *
 * Pure function — no I/O, no side-effects. All inputs are already present in
 * the snapshot so no new Redis reads are needed.
 */
export function computeSessionRiskScore(inputs: RiskInputs): number {
  let score = 80

  if (inputs.halted) score -= 50
  if (inputs.paused) score -= 45

  // Cap the reject penalty at 5 rejects (-25 total) to avoid double-penalising
  const rejectPenalty = Math.min(inputs.consecutiveRejects, 5) * 5
  score -= rejectPenalty

  if (inputs.signalAgeSec != null && inputs.signalAgeSec > 120) score -= 10
  if (inputs.netPnlUsd != null && inputs.netPnlUsd < 0) score -= 5

  return Math.max(0, Math.min(100, score))
}

export type SessionHealth = { score: number; band: RiskBand }

/**
 * Derive {score, band} from a system-status snapshot + day P&L.
 *
 * Mirrors the inputs the retired PortfolioStatsRibbon fed to
 * computeSessionRiskScore. The stale-signal penalty is not wired here — signals
 * are not part of this snapshot (a future enhancement, as before).
 */
export function deriveSessionHealth(
  systemStatus: HLSystemStatus | null,
  netPnlUsd: number | null,
): SessionHealth {
  const score = computeSessionRiskScore({
    halted: systemStatus?.halted ?? false,
    paused: systemStatus?.paused ?? false,
    consecutiveRejects: systemStatus?.circuitBreaker.consecutiveRejects ?? 0,
    signalAgeSec: null,
    netPnlUsd,
  })
  return { score, band: riskBand(score) }
}

// ---------------------------------------------------------------------------
// Display helpers (tone mapping + P&L formatting)
// ---------------------------------------------------------------------------

export function bandTone(band: RiskBand): SessionTone {
  if (band === 'safe') return 'success'
  if (band === 'moderate') return 'neutral'
  return 'danger'
}

export function pnlTone(pnl: number | null): SessionTone {
  if (pnl == null) return 'neutral'
  if (pnl > 0) return 'success'
  if (pnl < 0) return 'danger'
  return 'neutral'
}

export function formatPnl(pnl: number | null): string {
  if (pnl == null) return '—'
  const sign = pnl >= 0 ? '+' : ''
  return `${sign}$${pnl.toFixed(2)}`
}
