import { Badge } from '../ui/badge'
import { Button } from '../ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '../ui/card'
import { StatTile } from './StatTile'
import { formatNumber } from './formatters'
import { formatSignedPct, formatSignedUsd } from '../../lib/signedFormatters'
import { pnlTone } from '../../lib/pnlTone'
import type { HLPositionState } from '../../schemas/hyperliquid'

type PositionCardProps = {
  position: HLPositionState | null
  closeDisabled: boolean
  onClosePosition: (side: 'buy' | 'sell', size: number) => void
  className?: string
}

export function PositionCard({ position, closeDisabled, onClosePosition, className }: PositionCardProps) {
  return (
    <Card className={className}>
      <CardHeader>
        <div className="flex items-center gap-3">
          <CardTitle>Position</CardTitle>
          <Badge variant={position ? pnlTone(position.unrealizedPnlUsd) : 'neutral'}>
            {position ? position.side : 'flat'}
          </Badge>
        </div>
        {position && (
          <Button
            size="sm"
            variant="secondary"
            disabled={closeDisabled}
            onClick={() => onClosePosition(oppositeSide(position.side), position.size)}
          >
            Close
          </Button>
        )}
      </CardHeader>
      <CardContent className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <StatTile label="Size" value={position ? formatNumber(position.size, 4) : '—'} />
        <StatTile label="Entry" value={position ? `$${formatNumber(position.entryPrice)}` : '—'} />
        <StatTile label="Mark" value={position ? `$${formatNumber(position.markPrice)}` : '—'} />
        <StatTile
          label="Unrealized"
          value={position ? formatSignedUsd(position.unrealizedPnlUsd) : '—'}
          tone={position ? pnlTone(position.unrealizedPnlUsd) : 'neutral'}
        />
        <StatTile
          label="PnL %"
          value={position ? formatSignedPct(position.unrealizedPnlPct) : '—'}
          tone={position ? pnlTone(position.unrealizedPnlPct) : 'neutral'}
        />
        <StatTile label="Margin" value={position ? `$${formatNumber(position.marginUsedUsd)}` : '—'} />
      </CardContent>
    </Card>
  )
}

function oppositeSide(side: 'long' | 'short'): 'buy' | 'sell' {
  return side === 'long' ? 'sell' : 'buy'
}
