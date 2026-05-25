import { formatDisplayTimeFromMs, formatDisplayTimeFromSec } from '../../lib/displayTimezone'

export function formatNumber(value: number | null | undefined, digits = 2): string {
  if (value == null || Number.isNaN(value)) {
    return '—'
  }
  return value.toLocaleString('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })
}

export function formatCompact(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) {
    return '—'
  }
  return new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 }).format(value)
}

export function formatTime(timestamp: number | null | undefined): string {
  return formatDisplayTimeFromMs(timestamp)
}

export function formatTimeFromSec(timestampSec: number | null | undefined): string {
  return formatDisplayTimeFromSec(timestampSec)
}
