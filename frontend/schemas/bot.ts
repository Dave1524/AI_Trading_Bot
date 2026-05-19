import { z } from 'zod'

export const botStateSchema = z.union([
  z.literal('stopped'),
  z.literal('starting'),
  z.literal('running'),
  z.literal('stopping'),
])

export const botStatusResponseSchema = z.object({
  state: botStateSchema,
  docker_status: z.string(),
  paper_mode: z.boolean(),
  timestamp: z.number(),
})

export type BotState = z.infer<typeof botStateSchema>
export type BotStatusResponse = z.infer<typeof botStatusResponseSchema>
