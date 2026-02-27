interface EquityCurveProps {
  width?: number
  height?: number
  data?: number[]
}

export function EquityCurve({ width = 280, height = 80, data: propsData }: EquityCurveProps) {
  // Use provided data or default simulated data
  const data = propsData || [100, 102, 101, 104, 103, 107, 106, 109, 108, 112, 111, 114, 116, 115, 118, 120, 119, 122, 124, 123, 126, 128, 127, 130, 132]

  if (!data.length) return null

  const min = Math.min(...data)
  const max = Math.max(...data)
  const range = max - min || 1

  const points = data
    .map((v, i) => `${(i / (data.length - 1)) * width},${height - 4 - ((v - min) / range) * (height - 8)}`)
    .join(' ')
  const gradientPoints = `0,${height} ${points} ${width},${height}`

  return (
    <svg width={width} height={height} style={{ display: 'block' }}>
      <defs>
        <linearGradient id="eqGrad" x1="0" x2="0" y1="0" y2="1">
          <stop offset="0%" stopColor="#10b981" stopOpacity="0.3" />
          <stop offset="100%" stopColor="#10b981" stopOpacity="0.02" />
        </linearGradient>
      </defs>
      <polygon points={gradientPoints} fill="url(#eqGrad)" />
      <polyline points={points} fill="none" stroke="#10b981" strokeWidth="1.5" strokeLinecap="round" />
    </svg>
  )
}
