import { z } from 'zod'

export const riskEventSchema = z.object({
  ts: z.number(),
  market_id: z.string(),
  reason: z.string(),
  portfolio_exposure_pct: z.number(),
})

export const riskEventsResponseSchema = z.object({
  events: z.array(riskEventSchema),
  count: z.number(),
})

export const weightSnapshotSchema = z.object({
  ts: z.number(),
  weights: z.record(z.string(), z.number()),
  trigger: z.string(),
})

export const weightHistoryResponseSchema = z.object({
  history: z.array(weightSnapshotSchema),
  count: z.number(),
})

export const executorMetricsSchema = z.object({
  fill_count: z.number(),
  reject_count: z.number(),
  fill_rate: z.number(),
  slippage_avg_bps: z.number(),
  retry_count: z.number(),
  last_updated_ts: z.number().nullable(),
})

export type RiskEvent = z.infer<typeof riskEventSchema>
export type RiskEventsResponse = z.infer<typeof riskEventsResponseSchema>
export type WeightSnapshot = z.infer<typeof weightSnapshotSchema>
export type WeightHistoryResponse = z.infer<typeof weightHistoryResponseSchema>
export type ExecutorMetrics = z.infer<typeof executorMetricsSchema>
