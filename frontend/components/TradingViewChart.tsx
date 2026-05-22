import { useEffect, useRef, useState } from 'react'

interface TradingViewWidgetConstructor {
  new (options: Record<string, unknown>): unknown
}

declare global {
  interface Window {
    TradingView?: {
      widget: TradingViewWidgetConstructor
    }
  }
}

interface TradingViewChartProps {
  symbol?: string
  interval?: string
  theme?: 'dark' | 'light'
  height?: number | string
  width?: number | string
}

export function TradingViewChart({
  symbol = 'BTCUSD',
  interval = '5',
  theme = 'dark',
  height = 280,
  width = '100%',
}: TradingViewChartProps) {
  const [containerId] = useState(
    () => `tradingview_${Math.random().toString(36).slice(2)}`,
  )
  const [scriptLoaded, setScriptLoaded] = useState<boolean>(
    () => Boolean(window.TradingView),
  )
  const widgetInitializedRef = useRef(false)

  // Load TradingView script once
  useEffect(() => {
    if (scriptLoaded) return

    const existingScript = document.getElementById(
      'tradingview-widget-script',
    ) as HTMLScriptElement | null

    if (existingScript) {
      existingScript.addEventListener('load', () => setScriptLoaded(true), {
        once: true,
      })
      return
    }

    const script = document.createElement('script')
    script.id = 'tradingview-widget-script'
    script.src = 'https://s3.tradingview.com/tv.js'
    script.type = 'text/javascript'
    script.async = true
    script.onload = () => setScriptLoaded(true)
    document.head.appendChild(script)
  }, [scriptLoaded])

  // Initialize / update widget when ready
  useEffect(() => {
    if (!scriptLoaded || !window.TradingView) return

    // Avoid re-initializing the same widget instance
    if (widgetInitializedRef.current) {
      // TradingView widgets are mostly controlled by internal UI;
      // if defaults change, we let new mounts pick them up rather than hot-swapping.
      return
    }

    try {
      new window.TradingView.widget({
        container_id: containerId,
        symbol,
        interval,
        theme,
        style: '1',
        timezone: 'Etc/UTC',
        autosize: true,
        hide_legend: true,
        hide_side_toolbar: false,
        details: false,
        allow_symbol_change: true,
        enable_publishing: false,
        save_image: false,
        studies_overrides: {},
        overrides: {
          'paneProperties.background': '#0a0e17',
          'paneProperties.vertGridProperties.color': '#1b2332',
          'paneProperties.horzGridProperties.color': '#1b2332',
        },
      })
      widgetInitializedRef.current = true
    } catch (_e) {
      // Fail silently – widget is purely visual
      // console.error('Failed to initialize TradingView widget', _e)
    }
  }, [scriptLoaded, symbol, interval, theme, containerId])

  const styleWidth =
    typeof width === 'number' ? `${width}px` : width || '100%'
  const styleHeight =
    typeof height === 'number' ? `${height}px` : height || 280

  return (
    <div
      style={{
        width: styleWidth,
        height: styleHeight,
        borderRadius: 4,
        overflow: 'hidden',
      }}
    >
      {!scriptLoaded && (
        <div
          style={{
            width: '100%',
            height: '100%',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            color: '#6b7280',
            fontSize: 12,
          }}
        >
          Loading chart...
        </div>
      )}
      <div id={containerId} style={{ width: '100%', height: '100%' }} />
    </div>
  )
}

