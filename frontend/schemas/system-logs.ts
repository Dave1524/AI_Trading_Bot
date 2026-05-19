import { z } from 'zod'

export const systemLogSchema = z.object({
  time: z.string(),
  level: z.union([
    z.literal('info'),
    z.literal('warn'),
    z.literal('error'),
    z.literal('debug'),
  ]),
  msg: z.string(),
})

export const systemLogsResponseSchema = z.object({
  logs: z.array(systemLogSchema),
  count: z.number(),
})

export type SystemLog = z.infer<typeof systemLogSchema>
export type SystemLogsResponse = z.infer<typeof systemLogsResponseSchema>
