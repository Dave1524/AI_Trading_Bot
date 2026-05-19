import { z } from 'zod'

export const tradeSchema = z.object({
  trade_id: z.string().optional(),
  market_id: z.string().optional(),
  market_slug: z.string().nullable().optional(),
  direction: z.string().optional(),
  outcome: z.string().optional(),
  pnl_pct: z.number().optional(),
  timestamp_placed: z.number().optional(),
  timestamp_fill: z.number().nullable().optional(),
  size: z.number().optional(),
  expected_cost_bps: z.number().optional(),
  realized_cost_bps: z.number().optional(),
  setup_id: z.string().optional(),
  exit_reason_code: z.string().optional(),
  gas_usd: z.number().optional(),
  llm_usd: z.number().optional(),
  order_intent: z.string().optional(),
  filled: z.boolean().optional(),
})

export const tradeLogDataSchema = z.object({
  trades: z.array(tradeSchema),
  count: z.number(),
  _meta: z
    .object({
      source: z.union([z.literal('sqlite'), z.literal('redis')]),
      count: z.number(),
    })
    .optional(),
})

export const tradeLogDiagnosticsSchema = z.object({
  redis_key_count: z.number().nullable(),
  sqlite_total: z.number().nullable(),
  last_response: z.object({
    source: z.string().nullable(),
    count: z.number(),
    ts: z.number(),
  }),
  redis_error: z.string().optional(),
  sqlite_error: z.string().optional(),
})

export const tradeContextSchema = z.object({
  trade_id: z.string(),
  hypothesis_ids: z.array(z.string()),
  narrative_bias: z.number().nullable(),
  learner_weights: z.record(z.string(), z.number()).nullable(),
  ts_open: z.number(),
  market_slug: z.string(),
})

export const marketSummarySchema = z.object({
  market_slug: z.string(),
  trade_count: z.number(),
  win_rate: z.number(),
  total_pnl_usdc: z.number(),
  avg_pnl_usdc: z.number(),
})

export const setupSummarySchema = z.object({
  setup_id: z.string(),
  trade_count: z.number(),
  win_rate: z.number(),
  total_pnl_usdc: z.number(),
  avg_pnl_usdc: z.number(),
})

export const exitReasonRowSchema = z.object({
  exit_reason_code: z.string(),
  count: z.number(),
  win_rate: z.number(),
  avg_pnl_pct: z.number(),
})

export const exitReasonsResponseSchema = z.object({
  exit_reasons: z.array(exitReasonRowSchema),
})

export type Trade = z.infer<typeof tradeSchema>
export type TradeLogData = z.infer<typeof tradeLogDataSchema>
export type TradeLogDiagnostics = z.infer<typeof tradeLogDiagnosticsSchema>
export type TradeContext = z.infer<typeof tradeContextSchema>
export type MarketSummary = z.infer<typeof marketSummarySchema>
export type SetupSummary = z.infer<typeof setupSummarySchema>
export type ExitReasonRow = z.infer<typeof exitReasonRowSchema>
export type ExitReasonsResponse = z.infer<typeof exitReasonsResponseSchema>
