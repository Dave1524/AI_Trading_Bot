/**
 * User-facing times for Hyperliquid (and other trading UIs): fixed Europe/Amsterdam
 * so candle bars, event log, and chart axis match local market review regardless of
 * browser/OS timezone (and align with the command shell clock in App.tsx).
 */
export const DISPLAY_TIME_ZONE = 'Europe/Amsterdam'
export const DISPLAY_LOCALE = 'nl-NL'

export function formatDisplayTimeFromMs(timestampMs: number | null | undefined): string {
  if (timestampMs == null || Number.isNaN(timestampMs)) {
    return '—'
  }
  return new Date(timestampMs).toLocaleTimeString(DISPLAY_LOCALE, {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
    timeZone: DISPLAY_TIME_ZONE,
  })
}

export function formatDisplayTimeFromSec(timestampSec: number | null | undefined): string {
  if (timestampSec == null || Number.isNaN(timestampSec)) {
    return '—'
  }
  return formatDisplayTimeFromMs(timestampSec * 1000)
}
