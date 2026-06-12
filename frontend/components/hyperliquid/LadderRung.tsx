import { formatNumber, formatSignedR } from './formatters'
import { formatSignedPct } from '../../lib/signedFormatters'
import type { LadderRungModel, RungTone } from './positionLadder'

const _TONE_CLASS: Record<RungTone, string> = {
  neutral: 'text-[var(--color-text)]',
  success: 'text-[var(--color-success)]',
  danger: 'text-[var(--color-danger)]',
  accent: 'text-[var(--color-accent)]',
}

export function LadderRung({ rung }: { rung: LadderRungModel }) {
  const distance = _distanceLabel(rung)
  return (
    <div
      className={`flex items-baseline justify-between gap-3 rounded-lg px-2 py-1.5 ${
        rung.isMark ? 'border border-[var(--color-border-strong)] bg-[var(--color-surface-2)]/60' : ''
      } ${rung.isFilled ? 'opacity-50' : ''}`}
      data-rung={rung.kind}
      data-filled={rung.isFilled ? 'true' : undefined}
    >
      <span className="flex items-center gap-1.5 text-[11px] uppercase tracking-[0.16em] text-[var(--color-text-faint)]">
        {rung.isMark && <span aria-hidden className="text-[var(--color-accent)]">▸</span>}
        {rung.isFilled && <span aria-hidden className="text-[var(--color-success)] opacity-70">✓</span>}
        {rung.isRunner && (
          <span className="rounded bg-[var(--color-accent)]/20 px-1 py-0.5 text-[9px] font-semibold tracking-widest text-[var(--color-accent)]">
            RUNNER
          </span>
        )}
        {rung.label}
      </span>
      <span className="flex items-baseline gap-3">
        <span className={`font-mono text-sm font-semibold ${_TONE_CLASS[rung.tone]}`}>
          {rung.price == null ? '—' : formatNumber(rung.price)}
        </span>
        <span className="w-28 text-right font-mono text-[11px] text-[var(--color-text-muted)]">
          {distance}
        </span>
      </span>
    </div>
  )
}

function _distanceLabel(rung: LadderRungModel): string {
  if (rung.kind === 'liq') {
    return '1× paper'
  }
  const parts: string[] = []
  if (rung.distancePct != null) {
    parts.push(formatSignedPct(rung.distancePct, 1))
  }
  if (rung.distanceR != null) {
    parts.push(formatSignedR(rung.distanceR))
  }
  return parts.join(' · ')
}
