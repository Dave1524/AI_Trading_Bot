import { useEffect, useRef } from 'react'
import type { Candle } from '../types'

interface CandlestickChartProps {
  data: Candle[]
  width?: number
  height?: number
  label?: string
}

export function CandlestickChart({ data, width = 600, height = 280 }: CandlestickChartProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null)

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas || !data.length) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return

    const dpr = window.devicePixelRatio || 1
    canvas.width = width * dpr
    canvas.height = height * dpr
    ctx.scale(dpr, dpr)

    // Clear
    ctx.fillStyle = '#0a0e17'
    ctx.fillRect(0, 0, width, height)

    const padding = { top: 20, right: 60, bottom: 30, left: 12 }
    const chartW = width - padding.left - padding.right
    const chartH = height - padding.top - padding.bottom

    const allPrices = data.flatMap((d) => [d.high, d.low])
    const minP = Math.min(...allPrices)
    const maxP = Math.max(...allPrices)
    const range = maxP - minP || 1

    const yScale = (price: number) => padding.top + chartH - ((price - minP) / range) * chartH
    const candleW = Math.max(2, (chartW / data.length) * 0.65)
    const gap = chartW / data.length

    // Grid lines
    ctx.strokeStyle = '#1a2035'
    ctx.lineWidth = 0.5
    for (let i = 0; i <= 4; i++) {
      const y = padding.top + (chartH / 4) * i
      ctx.beginPath()
      ctx.moveTo(padding.left, y)
      ctx.lineTo(width - padding.right, y)
      ctx.stroke()

      // Price labels
      const price = maxP - (range / 4) * i
      ctx.fillStyle = '#4a5568'
      ctx.font = "10px 'JetBrains Mono', monospace"
      ctx.textAlign = 'left'
      ctx.fillText(price.toFixed(1), width - padding.right + 6, y + 3)
    }

    // Volume bars (background)
    const maxVol = Math.max(...data.map((d) => d.volume))
    data.forEach((d, i) => {
      const x = padding.left + i * gap + gap / 2
      const volH = (d.volume / maxVol) * chartH * 0.15
      ctx.fillStyle = d.close >= d.open ? 'rgba(16, 185, 129, 0.12)' : 'rgba(239, 68, 68, 0.12)'
      ctx.fillRect(x - candleW / 2, padding.top + chartH - volH, candleW, volH)
    })

    // Candles
    data.forEach((d, i) => {
      const x = padding.left + i * gap + gap / 2
      const bullish = d.close >= d.open
      const color = bullish ? '#10b981' : '#ef4444'

      // Wick
      ctx.strokeStyle = color
      ctx.lineWidth = 1
      ctx.beginPath()
      ctx.moveTo(x, yScale(d.high))
      ctx.lineTo(x, yScale(d.low))
      ctx.stroke()

      // Body
      const bodyTop = yScale(Math.max(d.open, d.close))
      const bodyBot = yScale(Math.min(d.open, d.close))
      const bodyH = Math.max(1, bodyBot - bodyTop)
      ctx.fillStyle = color
      ctx.fillRect(x - candleW / 2, bodyTop, candleW, bodyH)
    })

    // Current price line
    const lastPrice = data[data.length - 1].close
    const lastY = yScale(lastPrice)
    ctx.setLineDash([4, 3])
    ctx.strokeStyle = '#f59e0b'
    ctx.lineWidth = 1
    ctx.beginPath()
    ctx.moveTo(padding.left, lastY)
    ctx.lineTo(width - padding.right, lastY)
    ctx.stroke()
    ctx.setLineDash([])

    // Price tag
    ctx.fillStyle = '#f59e0b'
    ctx.fillRect(width - padding.right + 1, lastY - 8, 55, 16)
    ctx.fillStyle = '#0a0e17'
    ctx.font = "bold 9px 'JetBrains Mono', monospace"
    ctx.textAlign = 'center'
    ctx.fillText(lastPrice.toFixed(2), width - padding.right + 28, lastY + 3)
  }, [data, width, height])

  return (
    <div style={{ position: 'relative' }}>
      <canvas ref={canvasRef} style={{ width, height, borderRadius: 4 }} />
    </div>
  )
}
