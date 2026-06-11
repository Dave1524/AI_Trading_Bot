import { Badge } from '../ui/badge'
import { Button } from '../ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '../ui/card'
import { PositionHero } from './PositionHero'
import { PriceLadder } from './PriceLadder'
import { PositionRiskFrame } from './PositionRiskFrame'
import { formatNumber } from './formatters'
import { pnlTone } from '../../lib/pnlTone'
import { useAccountStore, useSessionStore } from '../../stores/hyperliquid'
import type { HLPositionState } from '../../schemas/hyperliquid'

type PositionCommandCenterProps = {
  closeDisabled: boolean
  // Slice C rewires this to the manual-intent path; Slice A preserves today's wiring.
  onClosePosition: (side: 'buy' | 'sell', size: number) => void
  className?: string
}

/** Smart container: reads the live position from the snapshot store and composes the
 *  in-position command centre (R-hero + price ladder + risk frame). Flat → quiet card. */
export function PositionCommandCenter({ closeDisabled, onClosePosition, className }: PositionCommandCenterProps) {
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
        <CardContent className="text-sm text-[var(--color-text-muted)]">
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
        <Button
          size="sm"
          variant="secondary"
          disabled={closeDisabled}
          onClick={() => onClosePosition(_oppositeSide(position.side), position.size)}
        >
          Close
        </Button>
      </CardHeader>
      <CardContent className="space-y-4">
        <PositionHero
          rMultiple={position.rMultiple}
          unrealizedPnlUsd={position.unrealizedPnlUsd}
          unrealizedPnlPct={position.unrealizedPnlPct}
        />
        <PriceLadder position={position} />
        <PositionRiskFrame position={position} nowMs={nowMs} />
      </CardContent>
    </Card>
  )
}

function _oppositeSide(side: HLPositionState['side']): 'buy' | 'sell' {
  return side === 'long' ? 'sell' : 'buy'
}
