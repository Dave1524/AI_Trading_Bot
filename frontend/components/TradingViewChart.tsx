import { useEffect, useRef } from 'react'
import { createChart, ColorType } from 'lightweight-charts'

import type { Candle } from '../schemas/market-data'

interface TradingViewChartProps {
  candles: Candle[]
  theme?: 'dark' | 'light'
  height?: number | string
  width?: number | string
}

export function TradingViewChart({
  candles,
  theme = 'dark',
  height = 280,
  width = '100%',
}: TradingViewChartProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const chartRef = useRef<ReturnType<typeof createChart> | null>(null)
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const seriesRef = useRef<any>(null)

  // Initialize chart
  useEffect(() => {
    if (!containerRef.current) return

    const chart = createChart(containerRef.current, {
      layout: {
        background: {
          type: ColorType.Solid,
          color: theme === 'dark' ? '#0a0e17' : '#ffffff',
        },
        textColor: theme === 'dark' ? '#d1d5db' : '#1f2937',
        attributionLogo: false,
      },
      timeScale: {
        timeVisible: true,
        secondsVisible: false,
      },
      grid: {
        vertLines: {
          color: theme === 'dark' ? '#1b2332' : '#e5e7eb',
        },
        horzLines: {
          color: theme === 'dark' ? '#1b2332' : '#e5e7eb',
        },
      },
      width: containerRef.current.clientWidth,
      height: typeof height === 'number' ? height : 400,
    })

    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const candlestickSeries = chart.addSeries('Candlestick' as any, {
      upColor: '#22c55e',
      downColor: '#ef4444',
      borderUpColor: '#22c55e',
      borderDownColor: '#ef4444',
      wickUpColor: '#22c55e',
      wickDownColor: '#ef4444',
    })

    chartRef.current = chart
    seriesRef.current = candlestickSeries

    const handleResize = () => {
      if (containerRef.current && chartRef.current) {
        const rect = containerRef.current.getBoundingClientRect()
        chartRef.current.applyOptions({
          width: rect.width,
          height: typeof height === 'number' ? height : rect.height,
        })
      }
    }

    window.addEventListener('resize', handleResize)

    return () => {
      window.removeEventListener('resize', handleResize)
      chart.remove()
      chartRef.current = null
      seriesRef.current = null
    }
  }, [height, theme])

  // Update candles
  useEffect(() => {
    if (!seriesRef.current || candles.length === 0) return

    const chartCandles = candles.map(c => ({
      time: Math.floor(c.time / 1000) as unknown as string,
      open: c.open,
      high: c.high,
      low: c.low,
      close: c.close,
    }))

    seriesRef.current.setData(chartCandles)

    if (chartRef.current) {
      chartRef.current.timeScale().fitContent()
    }
  }, [candles])

  const styleWidth = typeof width === 'number' ? `${width}px` : width || '100%'
  const styleHeight = typeof height === 'number' ? `${height}px` : height || '400px'

  return (
    <div
      ref={containerRef}
      style={{
        width: styleWidth,
        height: styleHeight,
        borderRadius: 4,
        overflow: 'hidden',
      }}
    />
  )
}

