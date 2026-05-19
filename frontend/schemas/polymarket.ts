import { z } from 'zod'

export const polymarketMarketSchema = z.object({
  id: z.string(),
  market: z.string(),
  yes: z.number(),
  no: z.number(),
  volume: z.string(),
  expiry: z.string(),
  trend: z.union([z.literal('up'), z.literal('down'), z.literal('flat')]),
  change: z.number(),
  asset: z.string().optional(),
  slug: z.string().optional(),
})

export const polymarketMarketsResponseSchema = z.object({
  markets: z.array(polymarketMarketSchema),
  count: z.number(),
  timestamp: z.number(),
})

export type PolymarketMarket = z.infer<typeof polymarketMarketSchema>
export type PolymarketMarketsResponse = z.infer<typeof polymarketMarketsResponseSchema>
