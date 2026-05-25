export type PnlTone = 'neutral' | 'success' | 'danger'

export function pnlTone(value: number | null | undefined): PnlTone {
  if (value == null || Number.isNaN(value)) return 'neutral'
  return value >= 0 ? 'success' : 'danger'
}
