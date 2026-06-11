import { formatSignedR } from './formatters'
import { formatSignedPct, formatSignedUsd } from '../../lib/signedFormatters'
import { pnlTone } from '../../lib/pnlTone'

type PositionHeroProps = {
  rMultiple: number | null | undefined
  unrealizedPnlUsd: number
  unrealizedPnlPct: number
}

const _TONE_CLASS = {
  neutral: 'text-[var(--color-text)]',
  success: 'text-[var(--color-success)]',
  danger: 'text-[var(--color-danger)]',
} as const

/** The one hero number per surface: unrealized PnL in R, with $ / % underneath. */
export function PositionHero({ rMultiple, unrealizedPnlUsd, unrealizedPnlPct }: PositionHeroProps) {
  const tone = pnlTone(unrealizedPnlUsd)
  return (
    <div>
      <div className="text-[10px] uppercase tracking-[0.2em] text-[var(--color-text-faint)]">
        Unrealized
      </div>
      <div className={`font-mono text-2xl font-semibold ${_TONE_CLASS[tone]}`}>
        {rMultiple == null ? '—' : formatSignedR(rMultiple)}
      </div>
      <div className="font-mono text-xs text-[var(--color-text-muted)]">
        {formatSignedUsd(unrealizedPnlUsd)} · {formatSignedPct(unrealizedPnlPct)}
      </div>
    </div>
  )
}
