import { Badge } from '../ui/badge'

type EngineStateChipProps = {
  lifecycle: string | null | undefined
}

type ChipSpec = { label: string; variant: 'neutral' | 'accent' | 'success' }

// SPEC-009 lifecycle → operator-facing engine state. TRAILING is entered exactly when
// the executor locks the breakeven stop and starts ratcheting, so it reads "Trailing".
const _STATE: Record<string, ChipSpec> = {
  FILLED: { label: 'Filling', variant: 'neutral' },
  STOP_VERIFIED: { label: 'Protected', variant: 'accent' },
  TARGET_VERIFIED: { label: 'Protected', variant: 'accent' },
  ACTIVE: { label: 'Protected', variant: 'accent' },
  TRAILING: { label: 'Trailing', variant: 'success' },
  FULL_EXIT: { label: 'Closed', variant: 'neutral' },
  POST_TRADE: { label: 'Closed', variant: 'neutral' },
}

export function EngineStateChip({ lifecycle }: EngineStateChipProps) {
  if (!lifecycle) {
    return null
  }
  const spec = _STATE[lifecycle] ?? { label: lifecycle, variant: 'neutral' as const }
  return (
    <Badge variant={spec.variant} title={lifecycle}>
      {spec.label}
    </Badge>
  )
}
