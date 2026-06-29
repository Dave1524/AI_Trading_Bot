/**
 * User-facing times for Hyperliquid (and other trading UIs): fixed Europe/Amsterdam
 * so candle bars, event log, and chart axis match local market review regardless of
 * browser/OS timezone (and align with the command shell clock in App.tsx).
 *
 * ADR-006: The canonical display timezone is Europe/Amsterdam. Every human-facing
 * timestamp MUST carry a visible zone abbreviation (CEST / CET) so readers can
 * never mistake an Amsterdam time for UTC. Use formatDisplayTimeWithLabel() for
 * the app shell clock and any standalone time display; use formatDisplayTimeFromMs()
 * only where the surrounding UI already provides the zone context.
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

/**
 * Format a millisecond timestamp as "HH:MM:SS ABBR" where ABBR is the DST-aware
 * zone abbreviation for Europe/Amsterdam (CEST in summer, CET in winter).
 *
 * Use this for any standalone time display where the zone context is not already
 * clear from the UI — e.g. the app shell clock, "last updated" labels.
 */
export function formatDisplayTimeWithLabel(timestampMs: number | null | undefined): string {
  if (timestampMs == null || Number.isNaN(timestampMs)) {
    return '—'
  }
  const date = new Date(timestampMs)
  const timeStr = date.toLocaleTimeString(DISPLAY_LOCALE, {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
    timeZone: DISPLAY_TIME_ZONE,
  })
  // Extract the DST-aware short zone abbreviation (e.g. "CEST", "CET").
  // timeZoneName: 'short' gives "CEST" in summer and "CET" in winter for
  // Europe/Amsterdam in nl-NL locale.
  const parts = new Intl.DateTimeFormat(DISPLAY_LOCALE, {
    timeZone: DISPLAY_TIME_ZONE,
    timeZoneName: 'short',
  }).formatToParts(date)
  const abbr = parts.find((p) => p.type === 'timeZoneName')?.value ?? DISPLAY_TIME_ZONE
  return `${timeStr} ${abbr}`
}
