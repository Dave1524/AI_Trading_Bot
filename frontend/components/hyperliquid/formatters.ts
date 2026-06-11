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

export function formatSignedR(value: number | null | undefined, digits = 2): string {
  if (value == null || Number.isNaN(value)) {
    return '—'
  }
  const sign = value >= 0 ? '+' : '-'
  return `${sign}${Math.abs(value).toFixed(digits)}R`
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null || Number.isNaN(seconds) || seconds < 0) {
    return '—'
  }
  const total = Math.floor(seconds)
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  if (h > 0) {
    return `${h}h${String(m).padStart(2, '0')}m`
  }
  if (m > 0) {
    return `${m}m${String(s).padStart(2, '0')}s`
  }
  return `${s}s`
}
