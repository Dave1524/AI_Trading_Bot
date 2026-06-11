import { EngineStateChip } from './EngineStateChip'
import { StatTile } from './StatTile'
import { formatDuration, formatNumber, formatSignedR } from './formatters'
import type { HLPositionState } from '../../schemas/hyperliquid'

type PositionRiskFrameProps = {
  position: HLPositionState
  nowMs: number
}

/** Risk + lifecycle context: 1R, MAE/MFE, time-in-trade, time-stop countdown, setup/regime. */
export function PositionRiskFrame({ position, nowMs }: PositionRiskFrameProps) {
  const elapsedSec = position.openedAtMs != null ? (nowMs - position.openedAtMs) / 1000 : null
  const timeStopRemainingSec =
    position.timeStopSec && elapsedSec != null ? Math.max(0, position.timeStopSec - elapsedSec) : null
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between">
        <span className="text-[10px] uppercase tracking-[0.2em] text-[var(--color-text-faint)]">Engine</span>
        <EngineStateChip lifecycle={position.lifecycle} />
      </div>
      <div className="grid grid-cols-3 gap-1.5 sm:grid-cols-3">
        <StatTile label="1R" value={position.initialRiskUsd != null ? `$${formatNumber(position.initialRiskUsd)}` : '—'} />
        <StatTile label="MAE" value={formatSignedR(position.maeR)} tone={_excursionTone(position.maeR)} />
        <StatTile label="MFE" value={formatSignedR(position.mfeR)} tone={_excursionTone(position.mfeR)} />
        <StatTile label="In trade" value={formatDuration(elapsedSec)} />
        <StatTile label="Time stop" value={formatDuration(timeStopRemainingSec)} />
        <StatTile label="Regime" value={position.regimeAtEntry ?? '—'} />
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-[var(--color-text-muted)]">
        <span>
          setup <span className="text-[var(--color-text)]">{position.setupId ?? '—'}</span>
        </span>
        <span>
          conf <span className="text-[var(--color-text)]">{position.confidence != null ? formatNumber(position.confidence, 2) : '—'}</span>
        </span>
      </div>
    </div>
  )
}

function _excursionTone(value: number | null | undefined): 'success' | 'danger' | 'neutral' {
  if (value == null || value === 0) return 'neutral'
  return value > 0 ? 'success' : 'danger'
}
