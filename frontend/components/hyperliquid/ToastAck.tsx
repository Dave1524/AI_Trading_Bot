import { CheckCircle2, Loader2, XCircle } from 'lucide-react'

import type { IntentToast } from '../../hooks/useManualIntents'

type ToastAckProps = {
  toast: IntentToast | null
  onDismiss: () => void
}

const _ACTION_LABEL: Record<string, string> = {
  close: 'Close position',
  partial_close: 'Partial close',
  stop_breakeven: 'Stop to breakeven',
  adjust_stop: 'Adjust stop',
  adjust_target: 'Adjust target',
}

const _STATUS_CLASS: Record<IntentToast['status'], string> = {
  pending: 'border-[var(--color-border)] text-[var(--color-text-muted)]',
  applied: 'border-[var(--color-success)]/40 text-[var(--color-success)]',
  rejected: 'border-[var(--color-danger)]/40 text-[var(--color-danger)]',
}

/** Dumb ack banner for the last manual intent: pending → applied / rejected+reason. */
export function ToastAck({ toast, onDismiss }: ToastAckProps) {
  if (!toast) return null
  const label = _ACTION_LABEL[toast.action] ?? toast.action
  return (
    <div
      role="status"
      className={`flex items-center gap-2 rounded-xl border bg-[var(--color-surface)]/70 px-3 py-2 text-sm ${_STATUS_CLASS[toast.status]}`}
    >
      {toast.status === 'pending' && <Loader2 className="h-4 w-4 animate-spin" aria-hidden />}
      {toast.status === 'applied' && <CheckCircle2 className="h-4 w-4" aria-hidden />}
      {toast.status === 'rejected' && <XCircle className="h-4 w-4" aria-hidden />}
      <span className="font-medium">{label}</span>
      <span className="text-[var(--color-text-muted)]">
        {toast.status === 'pending' && 'awaiting engine…'}
        {toast.status === 'applied' && 'applied by the engine'}
        {toast.status === 'rejected' && (toast.reason ?? 'rejected')}
      </span>
      {toast.status !== 'pending' && (
        <button
          type="button"
          onClick={onDismiss}
          className="ml-auto text-xs uppercase tracking-wide text-[var(--color-text-faint)] hover:text-[var(--color-text)]"
        >
          Dismiss
        </button>
      )}
    </div>
  )
}
