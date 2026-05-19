import { z } from 'zod'

export const candleSchema = z.object({
  time: z.number(),
  open: z.number(),
  high: z.number(),
  low: z.number(),
  close: z.number(),
  volume: z.number(),
})

export const marketDataResponseSchema = z.object({
  asset: z.string(),
  timeframe: z.string(),
  candles: z.array(candleSchema),
  last_updated: z.number(),
})

export type Candle = z.infer<typeof candleSchema>
export type MarketDataResponse = z.infer<typeof marketDataResponseSchema>
