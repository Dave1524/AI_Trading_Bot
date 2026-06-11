import type { HLPositionState } from '../../schemas/hyperliquid'
import { pnlTone } from '../../lib/pnlTone'
import { formatSignedR } from './formatters'

type PositionPillProps = {
  position: HLPositionState
  isSelected: boolean
  onClick: () => void
}

const _TONE: Record<string, string> = {
  success: 'border-[var(--color-success)]/40 bg-[var(--color-success)]/10 text-[var(--color-success)]',
  danger: 'border-[var(--color-danger)]/40 bg-[var(--color-danger)]/10 text-[var(--color-danger)]',
  neutral: 'border-[var(--color-border)] bg-[var(--color-surface)] text-[var(--color-text-muted)]',
}

export function PositionPill({ position, isSelected, onClick }: PositionPillProps) {
  const tone = pnlTone(position.unrealizedPnlUsd)
  const rLabel = position.rMultiple != null ? formatSignedR(position.rMultiple) : null
  const ringClass = isSelected ? 'ring-1 ring-[var(--color-accent)]' : ''

  return (
    <button
      type="button"
      aria-label={`Switch to ${position.symbol}`}
      aria-pressed={isSelected}
      onClick={onClick}
      className={`flex items-center gap-1.5 rounded-full border px-3 py-1 font-mono text-xs font-semibold transition ${_TONE[tone]} ${ringClass}`}
    >
      <span className="uppercase">{position.symbol}</span>
      <span className="opacity-75">{position.side === 'long' ? 'L' : 'S'}</span>
      {rLabel && <span>{rLabel}</span>}
    </button>
  )
}
