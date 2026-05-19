import { z } from 'zod'

export const latencyEventSchema = z.object({
  cycle_id: z.string(),
  agent_name: z.string(),
  stage_name: z.string(),
  start_ms: z.number(),
  end_ms: z.number(),
  duration_ms: z.number(),
  status: z.union([z.literal('success'), z.literal('failure'), z.literal('timeout')]),
  error_msg: z.string().nullable(),
  metadata: z.record(z.string(), z.unknown()),
})

export const latencyStageStatsSchema = z.object({
  agent_name: z.string(),
  stage_name: z.string(),
  p50: z.number(),
  p95: z.number(),
  p99: z.number(),
  min: z.number(),
  max: z.number(),
  count: z.number(),
  sla_breach_pct: z.number(),
})

export const criticalPathStatsSchema = z.object({
  p50: z.number(),
  p95: z.number(),
  p99: z.number(),
  min: z.number(),
  max: z.number(),
  count: z.number(),
  sla_ms: z.number(),
})

export const latencySummaryResponseSchema = z.object({
  stages: z.array(latencyStageStatsSchema),
  critical_path: criticalPathStatsSchema,
  total_events: z.number(),
})

export const latencyEventsResponseSchema = z.object({
  events: z.array(latencyEventSchema),
  count: z.number(),
})

export type LatencyEvent = z.infer<typeof latencyEventSchema>
export type LatencyStageStats = z.infer<typeof latencyStageStatsSchema>
export type CriticalPathStats = z.infer<typeof criticalPathStatsSchema>
export type LatencySummaryResponse = z.infer<typeof latencySummaryResponseSchema>
export type LatencyEventsResponse = z.infer<typeof latencyEventsResponseSchema>
