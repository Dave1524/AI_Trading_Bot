import type { HLReadinessState } from '../../schemas/hyperliquid'

// Per-state presentation contract for EntryReadinessCard. Keeping this a data map
// (state → label/tone/headline/rows) is what lets the card stay a dumb renderer:
// the precedence + meaning live in services/hl/readiness.py, the look lives here.

export type ReadinessTone =
  | 'danger'
  | 'warning'
  | 'accent'
  | 'success'
  | 'muted'
  | 'neutral'

// Rows the card may render. The card pulls the value for each from the signal
// summary; the spec only decides WHICH rows a state shows.
export type ReadinessRow =
  | 'regime'
  | 'activeSetups'
  | 'setup'
  | 'side'
  | 'signalAge'
  | 'confidence'
  | 'conditions'
  | 'lastReject'
  | 'lastFired'
  | 'heldNote'
  | 'deferToPosition'

export type ReadinessSpec = {
  label: string
  tone: ReadinessTone
  headline: string
  visibleRows: ReadinessRow[]
}

// Regime + "Active now" appear in every flat-branch state (warming_up, armed,
// blocked, suppressed, watching). Halt states (feed_stale/halted/paused) show only
// the headline; in_position defers to the position command center.
export const READINESS_SPEC: Record<HLReadinessState, ReadinessSpec> = {
  feed_stale: {
    label: 'Feed stale',
    tone: 'danger',
    headline: 'Market feed stale — trading halted',
    visibleRows: [],
  },
  halted: {
    label: 'Halted',
    tone: 'danger',
    headline: 'Kill switch active — trading halted',
    visibleRows: [],
  },
  paused: {
    label: 'Paused',
    tone: 'warning',
    headline: 'Session paused — entries suspended',
    visibleRows: [],
  },
  in_position: {
    label: 'In position',
    tone: 'success',
    headline: 'In position — entries paused',
    visibleRows: ['deferToPosition'],
  },
  warming_up: {
    label: 'Warming up',
    tone: 'accent',
    headline: 'Classifier warming up — no read yet',
    visibleRows: ['regime', 'activeSetups'],
  },
  armed: {
    label: 'Armed',
    tone: 'success',
    headline: 'Setup armed — entry ready',
    visibleRows: ['regime', 'activeSetups', 'setup', 'side', 'signalAge', 'confidence', 'conditions'],
  },
  blocked: {
    label: 'Blocked',
    tone: 'warning',
    headline: 'Risk blocked this entry',
    visibleRows: ['regime', 'activeSetups', 'setup', 'side', 'confidence', 'lastReject'],
  },
  suppressed: {
    label: 'Suppressed',
    tone: 'muted',
    headline: 'Signal held — not in the active set',
    visibleRows: ['regime', 'activeSetups', 'setup', 'lastFired', 'heldNote'],
  },
  watching: {
    label: 'Watching',
    tone: 'neutral',
    headline: 'Monitoring for a setup',
    visibleRows: ['regime', 'activeSetups'],
  },
}

// Badge has no dedicated "muted" variant — it reads as a quiet neutral.
const _TONE_TO_BADGE: Record<ReadinessTone, 'danger' | 'warning' | 'accent' | 'success' | 'neutral'> = {
  danger: 'danger',
  warning: 'warning',
  accent: 'accent',
  success: 'success',
  muted: 'neutral',
  neutral: 'neutral',
}

export function badgeVariantForTone(tone: ReadinessTone) {
  return _TONE_TO_BADGE[tone]
}
