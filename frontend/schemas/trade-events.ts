import { z } from 'zod'

export const tradeEventSchema = z.object({
  trade_id: z.string(),
  type: z.literal('trade'),
  time: z.string(),
  outcome: z.string(),
  direction: z.string(),
  pnl_pct: z.number(),
  setup_id: z.string(),
  size: z.number(),
  msg: z.string(),
  market_id: z.string(),
  exit_reason_code: z.string(),
  timestamp_placed: z.number(),
  timestamp_fill: z.number().nullable(),
  expected_cost_bps: z.number(),
  realized_cost_bps: z.number(),
  gas_usd: z.number(),
  llm_usd: z.number(),
})

export const tradeEventsResponseSchema = z.object({
  events: z.array(tradeEventSchema),
  count: z.number(),
})

export type TradeEvent = z.infer<typeof tradeEventSchema>
export type TradeEventsResponse = z.infer<typeof tradeEventsResponseSchema>
