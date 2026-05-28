import { ArrowDownRight, ArrowUpRight } from 'lucide-react'

import { Badge } from '../ui/badge'
import { Button } from '../ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '../ui/card'
import { Input } from '../ui/input'
import type { TicketState, TicketStatus } from '../../hooks/useOrderTicket'

type OrderTicketPanelProps = {
  ticketState: TicketState
  onTicketChange: (next: TicketState) => void
  ticketStatus: TicketStatus
  liveMode: boolean
  disabled: boolean
  onSubmit: () => void
  className?: string
}

export function OrderTicketPanel({
  ticketState,
  onTicketChange,
  ticketStatus,
  liveMode,
  disabled,
  onSubmit,
  className,
}: OrderTicketPanelProps) {
  const patch = (changes: Partial<TicketState>) => onTicketChange({ ...ticketState, ...changes })
  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle>Order Ticket</CardTitle>
        <Badge variant={liveMode ? 'live' : 'accent'}>
          {liveMode ? 'Live guarded' : 'Paper execution'}
        </Badge>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid grid-cols-2 gap-2">
          <Button
            variant={ticketState.side === 'buy' ? 'default' : 'secondary'}
            onClick={() => patch({ side: 'buy' })}
          >
            <ArrowUpRight size={16} />
            Buy
          </Button>
          <Button
            variant={ticketState.side === 'sell' ? 'danger' : 'secondary'}
            onClick={() => patch({ side: 'sell' })}
          >
            <ArrowDownRight size={16} />
            Sell
          </Button>
        </div>
        <div className="grid grid-cols-2 gap-2">
          <Button
            variant={ticketState.orderType === 'market' ? 'default' : 'secondary'}
            onClick={() => patch({ orderType: 'market' })}
          >
            Market
          </Button>
          <Button
            variant={ticketState.orderType === 'limit' ? 'default' : 'secondary'}
            onClick={() => patch({ orderType: 'limit' })}
          >
            Limit
          </Button>
        </div>
        <div className="space-y-3">
          <_Field
            label="Size"
            value={ticketState.size}
            onChange={(value) => patch({ size: value })}
          />
          <_Field
            label="Leverage"
            value={ticketState.leverage}
            onChange={(value) => patch({ leverage: value })}
          />
          {ticketState.orderType === 'limit' && (
            <_Field
              label="Limit Price"
              value={ticketState.limitPrice}
              onChange={(value) => patch({ limitPrice: value })}
            />
          )}
        </div>
        <Button
          className="w-full"
          variant={liveMode ? 'live' : ticketState.side === 'buy' ? 'default' : 'danger'}
          disabled={disabled}
          onClick={onSubmit}
        >
          {_submitLabel(ticketStatus.kind, liveMode)}
        </Button>
        <_StatusLine ticketStatus={ticketStatus} />
      </CardContent>
    </Card>
  )
}

function _Field({
  label,
  value,
  onChange,
}: {
  label: string
  value: string
  onChange: (value: string) => void
}) {
  return (
    <label className="block space-y-1">
      <span className="text-[11px] uppercase tracking-[0.18em] text-[var(--color-text-faint)]">
        {label}
      </span>
      <Input value={value} onChange={(event) => onChange(event.target.value)} />
    </label>
  )
}

function _StatusLine({ ticketStatus }: { ticketStatus: TicketStatus }) {
  const heading =
    ticketStatus.kind === 'filled'
      ? 'Filled'
      : ticketStatus.kind === 'rejected'
        ? 'Rejected'
        : 'Status'
  return (
    <div className="rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface)]/60 px-3 py-2 text-sm text-[var(--color-text-muted)]">
      <div className="font-semibold text-[var(--color-text)]">{heading}</div>
      <div>{ticketStatus.message}</div>
    </div>
  )
}

function _submitLabel(kind: TicketStatus['kind'], liveMode: boolean): string {
  if (kind === 'pending') return 'Submitting…'
  return liveMode ? 'Confirm Live Order' : 'Submit Paper Order'
}
