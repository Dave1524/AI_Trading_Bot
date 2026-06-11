import { useState } from 'react'

import { Button } from '../ui/button'
import { Input } from '../ui/input'

type ActionRowProps = {
  disabled: boolean
  currentStopPx: number | null
  currentTargetPx: number | null
  onStopBreakeven: () => void
  onAdjustStop: (px: number) => void
  onAdjustTarget: (px: number) => void
}

/** Dumb manage-position action row: Stop→BE plus stop/target price edits.
 *  Emits intents via callbacks; the engine validates (tighten-only by default). */
export function ActionRow({
  disabled,
  currentStopPx,
  currentTargetPx,
  onStopBreakeven,
  onAdjustStop,
  onAdjustTarget,
}: ActionRowProps) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button size="sm" variant="secondary" disabled={disabled} onClick={onStopBreakeven}>
        Stop → BE
      </Button>
      <PriceEdit
        label="Stop"
        placeholder={currentStopPx ? String(currentStopPx) : 'stop px'}
        disabled={disabled}
        onApply={onAdjustStop}
      />
      <PriceEdit
        label="Target"
        placeholder={currentTargetPx ? String(currentTargetPx) : '0 = trail-only'}
        disabled={disabled}
        allowZero
        onApply={onAdjustTarget}
      />
    </div>
  )
}

type PriceEditProps = {
  label: string
  placeholder: string
  disabled: boolean
  allowZero?: boolean
  onApply: (px: number) => void
}

function PriceEdit({ label, placeholder, disabled, allowZero = false, onApply }: PriceEditProps) {
  const [text, setText] = useState('')
  const px = Number(text)
  const isValid = text !== '' && Number.isFinite(px) && (allowZero ? px >= 0 : px > 0)
  return (
    <div className="flex items-center gap-1">
      <Input
        aria-label={`${label} price`}
        inputMode="decimal"
        placeholder={placeholder}
        value={text}
        disabled={disabled}
        onChange={(event) => setText(event.target.value)}
        className="h-8 w-28 text-right font-mono"
      />
      <Button
        size="sm"
        variant="secondary"
        disabled={disabled || !isValid}
        onClick={() => {
          onApply(px)
          setText('')
        }}
      >
        Set {label.toLowerCase()}
      </Button>
    </div>
  )
}
