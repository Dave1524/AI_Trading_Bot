import { z } from 'zod'

export const dockerContainerSchema = z.object({
  name: z.string(),
  status: z.string(),
  health: z.string().optional(),
})

export const dockerStatusResponseSchema = z.object({
  containers: z.array(dockerContainerSchema),
  timestamp: z.number(),
})

export type DockerContainer = z.infer<typeof dockerContainerSchema>
export type DockerStatusResponse = z.infer<typeof dockerStatusResponseSchema>
