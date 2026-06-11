import { EngineStateChip } from './EngineStateChip'
import { formatDuration, formatNumber, formatSignedR } from './formatters'
import { pnlTone } from '../../lib/pnlTone'
import type { HLPositionState } from '../../schemas/hyperliquid'

type PositionsRowProps = {
  position: HLPositionState
  isSelected: boolean
  onSelect: (symbol: string) => void
  nowMs: number
}

const _TONE_CLASS = {
  neutral: 'text-[var(--color-text)]',
  success: 'text-[var(--color-success)]',
  danger: 'text-[var(--color-danger)]',
} as const

export function PositionsRow({ position, isSelected, onSelect, nowMs }: PositionsRowProps) {
  const ageMs = position.openedAtMs != null ? nowMs - position.openedAtMs : null
  const ageSec = ageMs != null ? ageMs / 1000 : null
  const tone = pnlTone(position.unrealizedPnlUsd)
  const rowBg = isSelected
    ? 'bg-[var(--color-accent)]/8 border-[var(--color-accent)]/25'
    : 'bg-[var(--color-surface)]/40 border-[var(--color-border)]'

  return (
    <tr
      role="row"
      aria-selected={isSelected}
      className={`cursor-pointer border-b transition hover:bg-[var(--color-surface-2)]/60 ${rowBg}`}
      onClick={() => onSelect(position.symbol)}
    >
      <_Cell mono bold>{position.symbol}</_Cell>
      <_Cell mono>{position.side}</_Cell>
      <_Cell mono>{formatNumber(position.size, 4)}</_Cell>
      <_Cell mono>{formatNumber(position.entryPrice)}</_Cell>
      <_Cell mono>{formatNumber(position.markPrice)}</_Cell>
      <_Cell mono className={_TONE_CLASS[tone]}>
        {position.rMultiple != null ? formatSignedR(position.rMultiple) : formatNumber(position.unrealizedPnlUsd, 0)}
      </_Cell>
      <_Cell mono faint>{position.stopPx != null ? formatNumber(position.stopPx) : '—'}</_Cell>
      <_Cell mono faint>{position.targetPx != null ? formatNumber(position.targetPx) : '—'}</_Cell>
      <td className="px-2 py-1.5">
        <EngineStateChip lifecycle={position.lifecycle} />
      </td>
      <_Cell mono faint>{ageSec != null ? formatDuration(ageSec) : '—'}</_Cell>
    </tr>
  )
}

function _Cell({
  children,
  mono,
  bold,
  faint,
  className = '',
}: {
  children: React.ReactNode
  mono?: boolean
  bold?: boolean
  faint?: boolean
  className?: string
}) {
  return (
    <td
      className={`px-2 py-1.5 text-xs ${mono ? 'font-mono' : ''} ${bold ? 'font-semibold' : ''} ${faint ? 'text-[var(--color-text-muted)]' : 'text-[var(--color-text)]'} ${className}`}
    >
      {children}
    </td>
  )
}
