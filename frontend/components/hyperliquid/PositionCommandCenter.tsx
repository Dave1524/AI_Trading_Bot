import { Badge } from '../ui/badge'
import { Button } from '../ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '../ui/card'
import { ActionRow } from './ActionRow'
import { ClosePctSelector } from './ClosePctSelector'
import { PositionHero } from './PositionHero'
import { PriceLadder } from './PriceLadder'
import { PositionRiskFrame } from './PositionRiskFrame'
import { ToastAck } from './ToastAck'
import { formatNumber } from './formatters'
import { pnlTone } from '../../lib/pnlTone'
import { useAccountStore, useSessionStore } from '../../stores/hyperliquid'
import type { IntentToast, ManualIntentHandlers } from '../../hooks/useManualIntents'

type PositionCommandCenterProps = {
  intents: ManualIntentHandlers
  intentPending: boolean
  toast: IntentToast | null
  onDismissToast: () => void
  className?: string
}

/** Smart container: reads the live position from the snapshot store and composes the
 *  in-position command centre (R-hero + price ladder + risk frame + manage actions).
 *  Every action is an INTENT the executor validates and acks — never a direct
 *  mutation, never the manual-orders fake book. Flat → quiet card. */
export function PositionCommandCenter({
  intents,
  intentPending,
  toast,
  onDismissToast,
  className,
}: PositionCommandCenterProps) {
  const position = useAccountStore((s) => s.position)
  const nowMs = useSessionStore((s) => s.lastSyncAt) ?? Date.now()

  if (!position) {
    return (
      <Card className={className}>
        <CardHeader>
          <div className="flex items-center gap-3">
            <CardTitle>Position</CardTitle>
            <Badge variant="neutral">flat</Badge>
          </div>
        </CardHeader>
        <CardContent className="space-y-3 text-sm text-[var(--color-text-muted)]">
          <ToastAck toast={toast} onDismiss={onDismissToast} />
          No open position — the engine is watching for an entry.
        </CardContent>
      </Card>
    )
  }

  return (
    <Card className={className}>
      <CardHeader>
        <div className="flex flex-wrap items-center gap-3">
          <CardTitle>Position</CardTitle>
          <Badge variant={pnlTone(position.unrealizedPnlUsd)}>{position.side}</Badge>
          <span className="font-mono text-xs text-[var(--color-text-muted)]">
            {formatNumber(position.size, 4)} · 1× paper
          </span>
        </div>
        <Button size="sm" variant="danger" disabled={intentPending} onClick={intents.close}>
          Close
        </Button>
      </CardHeader>
      <CardContent className="space-y-3">
        <ToastAck toast={toast} onDismiss={onDismissToast} />
        <PositionHero
          rMultiple={position.rMultiple}
          unrealizedPnlUsd={position.unrealizedPnlUsd}
          unrealizedPnlPct={position.unrealizedPnlPct}
        />
        <PriceLadder position={position} />
        <ClosePctSelector
          positionSize={position.size}
          markPrice={position.markPrice}
          disabled={intentPending}
          onClosePct={intents.closePartial}
        />
        <ActionRow
          disabled={intentPending}
          currentStopPx={position.stopPx ?? null}
          currentTargetPx={position.targetPx ?? null}
          onStopBreakeven={intents.stopBreakeven}
          onAdjustStop={intents.adjustStop}
          onAdjustTarget={intents.adjustTarget}
        />
        <PositionRiskFrame position={position} nowMs={nowMs} />
      </CardContent>
    </Card>
  )
}
