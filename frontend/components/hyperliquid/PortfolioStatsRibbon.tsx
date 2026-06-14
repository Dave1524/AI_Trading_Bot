import { StatTile } from './StatTile'
import type { HLSystemStatus } from '../../schemas/hyperliquid'

// ---------------------------------------------------------------------------
// Session-health risk score
//
// This is a SESSION-HEALTH score (0=unhealthy, 100=healthy). It is deliberately
// DISTINCT from the M2.1 scorecard's edge-quality `risk_score` (which uses
// win_rate/R:R/drawdown and has the opposite polarity relative to naming
// conventions — higher means better edge quality there too, but the inputs
// differ). Label this as "Session Health" in the UI to avoid confusion.
//
// Formula (pure, documented, no side-effects):
//   base = 80
//   - halted  → -50 (engine hard-stopped: most severe)
//   - paused  → -45 (drawdown limit: session is suspended — elevated always)
//   - each consecutive reject: -5 (capped at -25 total)
//   - signal stale >120 s: -10
//   - negative day P&L: -5
//   Clamped to [0, 100].
//
// Paused is set to -45 so 80-45=35 < MODERATE_THRESHOLD(40) → always elevated.
//
// 3-band thresholds (config-able constants, not scattered literals):
//   >= SAFE_THRESHOLD (70)    → safe      → success tone
//   >= MODERATE_THRESHOLD (40) → moderate  → neutral tone
//   <  MODERATE_THRESHOLD      → elevated  → danger tone
// ---------------------------------------------------------------------------

export const SAFE_THRESHOLD = 70
export const MODERATE_THRESHOLD = 40

export type RiskBand = 'safe' | 'moderate' | 'elevated'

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
 * the snapshot so no new Redis reads are needed. The output feeds
 * PortfolioStatsRibbon directly.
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

// ---------------------------------------------------------------------------
// Tone helpers
// ---------------------------------------------------------------------------

type Tone = 'neutral' | 'success' | 'danger'

function _bandTone(band: RiskBand): Tone {
  if (band === 'safe') return 'success'
  if (band === 'moderate') return 'neutral'
  return 'danger'
}

function _pnlTone(pnl: number | null): Tone {
  if (pnl == null) return 'neutral'
  if (pnl > 0) return 'success'
  if (pnl < 0) return 'danger'
  return 'neutral'
}

function _fmtPnl(pnl: number | null): string {
  if (pnl == null) return '—'
  const sign = pnl >= 0 ? '+' : ''
  return `${sign}$${pnl.toFixed(2)}`
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

type PortfolioStatsRibbonProps = {
  systemStatus: HLSystemStatus | null
  netPnlUsd: number | null
  className?: string
}

/**
 * Always-visible portfolio stats ribbon: hero P&L numbers + a 0-100
 * session-health risk score with 3-band colour.
 *
 * Renders unconditionally (unlike SystemRibbon which returns null on nominal).
 * Mount between TerminalHeader and SystemRibbon in HyperliquidTerminalView.
 */
export function PortfolioStatsRibbon({
  systemStatus,
  netPnlUsd,
  className,
}: PortfolioStatsRibbonProps) {
  const consecutiveRejects = systemStatus?.circuitBreaker.consecutiveRejects ?? 0
  const halted = systemStatus?.halted ?? false
  const paused = systemStatus?.paused ?? false

  const score = computeSessionRiskScore({
    halted,
    paused,
    consecutiveRejects,
    signalAgeSec: null, // signals not passed here; stale-signal penalty is a future enhancement
    netPnlUsd,
  })

  const band = riskBand(score)
  const scoreTone = _bandTone(band)
  const pnlTone = _pnlTone(netPnlUsd)

  return (
    <div
      data-testid="portfolio-stats-ribbon"
      className={`flex items-center gap-2 ${className ?? ''}`}
    >
      <StatTile
        label="Day P&L"
        value={_fmtPnl(netPnlUsd)}
        tone={pnlTone}
      />
      <StatTile
        label="Session Risk"
        value={`${score}`}
        tone={scoreTone}
        sublabel={band}
      />
    </div>
  )
}
