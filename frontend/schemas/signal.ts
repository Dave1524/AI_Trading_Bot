import { z } from 'zod'

export const taSignalSchema = z.object({
  direction: z.string().nullable(),
  confidence: z.number().nullable(),
  probability: z.number().nullable(),
  ev_after_costs_bps: z.number().nullable(),
  setup_id: z.string().nullable(),
  expected_edge_bps: z.number().nullable(),
  expected_cost_bps: z.number().nullable(),
})

export const narrativeSignalDataSchema = z.object({
  bias: z.string().nullable(),
  confidence: z.number().nullable(),
  summary: z.string(),
  source: z.string().nullable(),
})

export const riskStateSchema = z.object({
  status: z.union([z.literal('approved'), z.literal('veto'), z.null()]),
  max_size_pct: z.number().nullable(),
  reason: z.string().nullable(),
})

export const lifecycleStateSchema = z.object({
  state: z.string(),
  market_id: z.string().optional(),
  next_market_id: z.string().optional(),
  resolution_time: z.number().optional(),
})

export const regimeStateSchema = z.object({
  regime: z.string(),
  volatility_bucket: z.string(),
  confidence: z.number().optional(),
  atr_pct: z.number().optional(),
  timestamp: z.number().optional(),
})

export const currentSignalResponseSchema = z.object({
  market_id: z.string().nullable(),
  market_ids: z.array(z.string()),
  ta_signal: taSignalSchema.nullable(),
  narrative_signal: narrativeSignalDataSchema.nullable(),
  risk_state: riskStateSchema.nullable(),
  lifecycle: lifecycleStateSchema.nullable(),
  regime: regimeStateSchema.nullable(),
  timestamp: z.number(),
})

export type TASignal = z.infer<typeof taSignalSchema>
export type NarrativeSignalData = z.infer<typeof narrativeSignalDataSchema>
export type RiskState = z.infer<typeof riskStateSchema>
export type LifecycleState = z.infer<typeof lifecycleStateSchema>
export type RegimeState = z.infer<typeof regimeStateSchema>
export type CurrentSignalResponse = z.infer<typeof currentSignalResponseSchema>
