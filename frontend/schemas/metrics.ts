import { z } from 'zod'

export const metricsSchema = z.object({
  timestamp: z.number(),
  metrics: z.object({
    win_rate: z.object({ win_rate_pct: z.number().optional() }).optional(),
    profitability: z.object({ net_pnl_usd: z.number().optional() }).optional(),
    cost_per_trade: z.object({ rolling_7d_avg_usd: z.number().optional() }).optional(),
  }),
})

export type MetricsData = z.infer<typeof metricsSchema>
