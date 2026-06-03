import { useCallback, useState } from 'react'

import { createHLOrder } from '../api/hyperliquid'
import { formatNumber } from '../components/hyperliquid/formatters'

export type TicketState = {
  side: 'buy' | 'sell'
  orderType: 'market' | 'limit'
  size: string
  leverage: string
  limitPrice: string
}

export type TicketStatusKind = 'idle' | 'pending' | 'filled' | 'rejected'

export type TicketStatus = {
  kind: TicketStatusKind
  message: string
}

type UseOrderTicketParams = {
  selectedSymbol: string
  liveMode: boolean
  refreshSnapshot: () => Promise<void>
}

type UseOrderTicketResult = {
  ticketState: TicketState
  setTicketState: (next: TicketState | ((prev: TicketState) => TicketState)) => void
  ticketStatus: TicketStatus
  submitOrder: () => Promise<void>
  closePosition: (side: 'buy' | 'sell', size: number, leverage?: number) => Promise<void>
}

const _DEFAULT_TICKET: TicketState = {
  side: 'buy',
  orderType: 'market',
  size: '0.05',
  leverage: '3',
  limitPrice: '',
}

const _DEFAULT_STATUS: TicketStatus = {
  kind: 'idle',
  message: 'Paper mode is active.',
}

export function useOrderTicket({
  selectedSymbol,
  liveMode,
  refreshSnapshot,
}: UseOrderTicketParams): UseOrderTicketResult {
  const [ticketState, setTicketState] = useState<TicketState>(_DEFAULT_TICKET)
  const [ticketStatus, setTicketStatus] = useState<TicketStatus>(_DEFAULT_STATUS)

  const submitOrder = useCallback(async () => {
    setTicketStatus({ kind: 'pending', message: 'Submitting order…' })
    try {
      const result = await createHLOrder({
        symbol: selectedSymbol,
        side: ticketState.side,
        orderType: ticketState.orderType,
        size: Number(ticketState.size),
        leverage: Number(ticketState.leverage),
        mode: liveMode ? 'live' : 'paper',
        limitPrice: ticketState.limitPrice ? Number(ticketState.limitPrice) : undefined,
      })
      await refreshSnapshot()
      setTicketStatus({
        kind: result.status === 'filled' ? 'filled' : 'pending',
        message:
          result.status === 'filled'
            ? `Filled ${result.side.toUpperCase()} @ ${formatNumber(result.executedPrice)}`
            : `${result.orderType.toUpperCase()} order accepted as ${result.status}`,
      })
    } catch (error) {
      setTicketStatus({
        kind: 'rejected',
        message: error instanceof Error ? error.message : 'Order submission failed',
      })
    }
  }, [selectedSymbol, ticketState, liveMode, refreshSnapshot])

  const closePosition = useCallback(
    async (side: 'buy' | 'sell', size: number, leverage = 1) => {
      setTicketStatus({ kind: 'pending', message: 'Closing position…' })
      try {
        const result = await createHLOrder({
          symbol: selectedSymbol,
          side,
          orderType: 'market',
          size,
          leverage,
          mode: liveMode ? 'live' : 'paper',
        })
        await refreshSnapshot()
        setTicketStatus({
          kind: result.status === 'filled' ? 'filled' : 'pending',
          message: result.status === 'filled' ? 'Position closed.' : 'Close order accepted.',
        })
      } catch (error) {
        setTicketStatus({
          kind: 'rejected',
          message: error instanceof Error ? error.message : 'Close failed',
        })
      }
    },
    [selectedSymbol, liveMode, refreshSnapshot],
  )

  return { ticketState, setTicketState, ticketStatus, submitOrder, closePosition }
}
