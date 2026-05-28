import { AlertTriangle, Info } from 'lucide-react'

import type { HLTerminalHint } from '../../schemas/hyperliquid'

type TerminalHintsProps = {
  hints: HLTerminalHint[]
}

type HintVariant = {
  icon: typeof AlertTriangle
  title: string
  tone: string
}

const _WARNING_TONE = 'border-[var(--color-warning)]/35 bg-[var(--color-warning)]/10 text-[var(--color-warning)]'
const _ACCENT_TONE = 'border-[var(--color-accent)]/30 bg-[var(--color-accent)]/10 text-[var(--color-text)]'

export function TerminalHints({ hints }: TerminalHintsProps) {
  if (hints.length === 0) return null
  return (
    <>
      {hints.map((hint, idx) => {
        const variant = _resolveVariant(hint.kind)
        return (
          <div
            key={`${hint.kind}-${idx}`}
            className={`flex items-start gap-3 rounded-2xl border px-4 py-3 ${variant.tone}`}
          >
            <variant.icon className="mt-0.5 h-5 w-5 shrink-0 opacity-90" />
            <div>
              <div className="text-sm font-semibold">{variant.title}</div>
              <div className="text-sm opacity-90">{hint.message}</div>
            </div>
          </div>
        )
      })}
    </>
  )
}

function _resolveVariant(kind: HLTerminalHint['kind']): HintVariant {
  if (kind === 'stale_features') {
    return { icon: AlertTriangle, title: 'Stale feature feed', tone: _WARNING_TONE }
  }
  if (kind === 'stale_signal') {
    return { icon: AlertTriangle, title: 'Stale strategy signal', tone: _WARNING_TONE }
  }
  return { icon: Info, title: 'Activity on other symbols', tone: _ACCENT_TONE }
}
