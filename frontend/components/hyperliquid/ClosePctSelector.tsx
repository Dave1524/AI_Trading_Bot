import { useState } from 'react'

import { Button } from '../ui/button'
import { Input } from '../ui/input'
import { formatNumber } from './formatters'

type ClosePctSelectorProps = {
  positionSize: number
  markPrice: number
  disabled: boolean
  onClosePct: (pct: number) => void
}

const _CHIPS = [25, 50, 75] as const

/** Dumb partial-close selector: 25/50/75 chips + free % + size/$ preview.
 *  Emits the chosen fraction; the smart container dispatches the intent. */
export function ClosePctSelector({
  positionSize,
  markPrice,
  disabled,
  onClosePct,
}: ClosePctSelectorProps) {
  const [pctText, setPctText] = useState<string>('50')
  const pct = _clampPct(Number(pctText))
  const closeSize = positionSize * (pct / 100)
  const closeUsd = closeSize * markPrice
  const isValid = pct > 0 && pct <= 100

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        {_CHIPS.map((chip) => (
          <Button
            key={chip}
            size="sm"
            variant={Number(pctText) === chip ? 'default' : 'secondary'}
            disabled={disabled}
            onClick={() => setPctText(String(chip))}
          >
            {chip}%
          </Button>
        ))}
        <Input
          aria-label="Close percent"
          inputMode="decimal"
          value={pctText}
          disabled={disabled}
          onChange={(event) => setPctText(event.target.value)}
          className="h-8 w-20 text-right font-mono"
        />
        <span className="text-xs text-[var(--color-text-muted)]">%</span>
        <Button
          size="sm"
          variant="secondary"
          disabled={disabled || !isValid}
          onClick={() => onClosePct(pct / 100)}
        >
          Close {formatNumber(pct, 0)}%
        </Button>
      </div>
      <div className="font-mono text-xs text-[var(--color-text-muted)]">
        {isValid
          ? `≈ ${formatNumber(closeSize, 4)} (${formatNumber(closeUsd, 2)} USD)`
          : 'Enter 1–100%'}
      </div>
    </div>
  )
}

function _clampPct(raw: number): number {
  if (!Number.isFinite(raw)) return 0
  return Math.min(Math.max(raw, 0), 100)
}
