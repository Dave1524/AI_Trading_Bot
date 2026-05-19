import { z } from 'zod'

export const hlLatencyStageSchema = z.object({
  stage_name: z.string(),
  p50_ms: z.number(),
  p95_ms: z.number(),
  p99_ms: z.number(),
  max_ms: z.number(),
  count: z.number(),
  budget_ms: z.number(),
  breached: z.boolean(),
})

export const hlLatencySummaryResponseSchema = z.object({
  stages: z.array(hlLatencyStageSchema),
  breached_stages: z.array(z.string()),
})

export type HLLatencyStage = z.infer<typeof hlLatencyStageSchema>
export type HLLatencySummaryResponse = z.infer<typeof hlLatencySummaryResponseSchema>
