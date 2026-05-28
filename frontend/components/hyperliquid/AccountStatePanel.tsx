import { Badge } from '../ui/badge'
import { Card, CardContent, CardHeader, CardTitle } from '../ui/card'
import { StatTile } from './StatTile'
import { formatNumber } from './formatters'
import type { HLAccountState } from '../../schemas/hyperliquid'

type AccountStatePanelProps = {
  account: HLAccountState | null
  className?: string
}

export function AccountStatePanel({ account, className }: AccountStatePanelProps) {
  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle>Account State</CardTitle>
        <Badge variant={account?.paperMode ? 'accent' : 'live'}>
          {account?.paperMode ? 'Paper capital' : 'Live capital'}
        </Badge>
      </CardHeader>
      <CardContent className="grid gap-3">
        <StatTile label="Equity" value={account ? `$${formatNumber(account.equityUsd)}` : '—'} />
        <StatTile
          label="Available"
          value={account ? `$${formatNumber(account.availableUsd)}` : '—'}
        />
        <StatTile
          label="Margin Used"
          value={account ? `$${formatNumber(account.marginUsedUsd)}` : '—'}
        />
        <StatTile
          label="Open Positions"
          value={account ? String(account.openPositionCount) : '0'}
        />
      </CardContent>
    </Card>
  )
}
