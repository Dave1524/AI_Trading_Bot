import { z } from 'zod'

const agentHealthSchema = z.object({
  connected: z.boolean(),
  last_seen: z.string().nullable(),
})

export const healthSchema = z.object({
  redis: z.string(),
  timestamp: z.number(),
  agents: z.record(z.string(), agentHealthSchema),
})

export type HealthData = z.infer<typeof healthSchema>
