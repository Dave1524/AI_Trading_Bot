import { z } from 'zod'

export const hlTerminalHintFillsSchema = z.object({
  kind: z.literal('fills_on_other_symbols'),
  symbols: z.array(z.string()),
  counts: z.record(z.string(), z.number()),
  message: z.string(),
})

export const hlTerminalHintStaleSignalSchema = z.object({
  kind: z.literal('stale_signal'),
  signalAgeSec: z.number(),
  message: z.string(),
})

export const hlTerminalHintStaleFeaturesSchema = z.object({
  kind: z.literal('stale_features'),
  feedLatencyMs: z.number(),
  message: z.string(),
})

export const hlTerminalHintSchema = z.discriminatedUnion('kind', [
  hlTerminalHintFillsSchema,
  hlTerminalHintStaleSignalSchema,
  hlTerminalHintStaleFeaturesSchema,
])

export type HLTerminalHintFills = z.infer<typeof hlTerminalHintFillsSchema>
export type HLTerminalHintStaleSignal = z.infer<typeof hlTerminalHintStaleSignalSchema>
export type HLTerminalHintStaleFeatures = z.infer<typeof hlTerminalHintStaleFeaturesSchema>
export type HLTerminalHint = z.infer<typeof hlTerminalHintSchema>
